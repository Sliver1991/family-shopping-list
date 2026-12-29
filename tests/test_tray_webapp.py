"""Unit tests for the PyQt6 system-tray supervisor (auto-restart, menu, double-click, hide-to-tray)."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

import tray_webapp  # noqa: E402


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def _wait_until(predicate, timeout: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_supervisor_detects_url_auto_restarts_and_stops_cleanly(qapp: QApplication, tmp_path: Path) -> None:
    counter_file = tmp_path / "runs.txt"
    log_file = tmp_path / "webapp.log"
    dummy_script = tmp_path / "dummy_server.py"
    dummy_script.write_text(
        f"""
import sys, time
from pathlib import Path
cf = Path(r"{counter_file}")
runs = int(cf.read_text()) if cf.exists() else 0
runs += 1
cf.write_text(str(runs))
print(f"Public URL: https://demo-test-{{runs}}.trycloudflare.com", flush=True)
if runs == 1:
    sys.exit(2)
while True:
    time.sleep(0.1)
""",
        encoding="utf-8",
    )

    seen_logs: list[str] = []
    seen_urls: list[str] = []
    sup = tray_webapp.ServerSupervisor(
        command=[sys.executable, "-u", str(dummy_script)],
        log_file=log_file,
        backoff_steps=(0.2,),
    )
    sup.log_line.connect(seen_logs.append)
    sup.url_changed.connect(seen_urls.append)

    try:
        sup.start()
        assert _wait_until(lambda: counter_file.exists() and int(counter_file.read_text()) >= 2), (
            "Supervisor should have restarted dummy server after exit code 2"
        )
        assert _wait_until(lambda: sup.public_url == "https://demo-test-2.trycloudflare.com")
        assert "https://demo-test-1.trycloudflare.com" in seen_urls
        assert "https://demo-test-2.trycloudflare.com" in seen_urls
        assert any("Restarting in" in line for line in seen_logs)
        assert log_file.is_file()
    finally:
        sup.stop()

    assert _wait_until(lambda: sup.status == "stopped")
    assert sup._proc is None


def test_tray_menu_copy_url_hide_on_close_and_double_click_local(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sup = tray_webapp.ServerSupervisor(
        command=[sys.executable, "-c", "pass"],
        log_file=tmp_path / "test.log",
    )
    tray, log_window, menu = tray_webapp.build_tray_controller(qapp, sup)

    actions = menu.actions()
    assert [a.text() for a in actions] == ["Copy URL", "Log Window", "Close Server"]
    assert not actions[0].isEnabled(), "Copy URL should be disabled before public URL is ready"

    # Showing and closing LogWindow hides it instead of quitting
    log_window.show()
    assert log_window.isVisible()
    log_window.close()
    QApplication.processEvents()
    assert not log_window.isVisible()

    # Clicking "Log Window" restores it
    actions[1].trigger()
    QApplication.processEvents()
    assert log_window.isVisible()
    log_window.hide()

    # Uvicorn bind line populates local_url (normalizing 0.0.0.0 -> 127.0.0.1)
    sup._scan_urls("INFO:     Uvicorn running on http://0.0.0.0:8765 (Press CTRL+C to quit)")
    assert sup.local_url == "http://127.0.0.1:8765"

    # Public URL enables "Copy URL" and clicking it copies the Cloudflare URL to clipboard
    QApplication.clipboard().clear()
    sup.public_url = "https://family-test.trycloudflare.com/k/tok123"
    sup.status_changed.emit("running", sup.public_url)
    QApplication.processEvents()
    assert actions[0].isEnabled()
    actions[0].trigger()
    QApplication.processEvents()
    assert QApplication.clipboard().text() == "https://family-test.trycloudflare.com/k/tok123"

    # Double-click opens the local URL, NOT the trycloudflare URL
    mock_open = MagicMock()
    monkeypatch.setattr(tray_webapp.webbrowser, "open", mock_open)
    tray.activated.emit(QSystemTrayIcon.ActivationReason.DoubleClick)
    QApplication.processEvents()
    mock_open.assert_called_once_with("http://127.0.0.1:8765")

    # Log window auto-appends incoming lines
    sup.log_line.emit("[12:00:00] Hello from test server")
    QApplication.processEvents()
    assert "Hello from test server" in log_window.log_view.toPlainText()


def test_cleanup_stale_run_webapp_kills_only_matching_script(tmp_path: Path) -> None:
    import subprocess

    target_script = tmp_path / "fake_run_webapp.py"
    other_script = tmp_path / "other_app.py"
    body = "import time\nwhile True:\n    time.sleep(0.1)\n"
    target_script.write_text(body, encoding="utf-8")
    other_script.write_text(body, encoding="utf-8")

    stale = subprocess.Popen([sys.executable, str(target_script)])
    unrelated = subprocess.Popen([sys.executable, str(other_script)])
    logs: list[str] = []
    try:
        time.sleep(0.3)
        cleaned = tray_webapp._cleanup_stale_run_webapp(target_script, logs.append)
        assert cleaned == 1
        assert any(str(stale.pid) in line for line in logs)
        assert stale.wait(timeout=3.0) is not None
        assert unrelated.poll() is None, "Unrelated process must not be terminated"
    finally:
        for p in (stale, unrelated):
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    p.kill()


def test_supervisor_scan_urls_preserves_tokenized_public_url(qapp: QApplication, tmp_path: Path) -> None:
    sup = tray_webapp.ServerSupervisor(
        command=[sys.executable, "-c", "pass"],
        log_file=tmp_path / "scan.log",
    )
    sup._scan_urls("  Public URL: https://demo-site.trycloudflare.com/k/abc123XYZ")
    assert sup.public_url == "https://demo-site.trycloudflare.com/k/abc123XYZ"
    # Subsequent bare URL log line must not overwrite the tokenized URL
    sup._scan_urls("Registered https://demo-site.trycloudflare.com")
    assert sup.public_url == "https://demo-site.trycloudflare.com/k/abc123XYZ"


def test_cleanup_stale_docker_tunnels_removes_matching_containers(monkeypatch: pytest.MonkeyPatch) -> None:
    from webapp.vendor import cloudflare_tunnel

    calls: list[list[str]] = []
    logs: list[str] = []

    # No-op when docker isn't installed
    monkeypatch.setattr(cloudflare_tunnel.shutil, "which", lambda _name: None)
    assert tray_webapp._cleanup_stale_docker_tunnels(tray_webapp.DOCKER_TUNNEL_PREFIXES, logs.append) == 0

    # Removes unique containers matching prefixes
    monkeypatch.setattr(cloudflare_tunnel.shutil, "which", lambda _name: "docker")

    def fake_run(cmd, **kwargs):
        calls.append(list(cmd))
        res = MagicMock()
        res.returncode = 0
        if cmd[:3] == ["docker", "ps", "-aq"]:
            if "shopping_cf_tunnel_" in cmd[-1]:
                res.stdout = "aaa111\nbbb222\n"
            else:
                res.stdout = "bbb222\nccc333\n"
        else:
            res.stdout = ""
        return res

    monkeypatch.setattr(cloudflare_tunnel.subprocess, "run", fake_run)
    removed = tray_webapp._cleanup_stale_docker_tunnels(tray_webapp.DOCKER_TUNNEL_PREFIXES, logs.append)
    assert removed == 3
    assert any("[Supervisor] Removing 3 stale tunnel Docker container" in line for line in logs)
    assert calls[0][:4] == ["docker", "ps", "-aq", "--filter"]
    assert calls[0][4] == "name=^shopping_cf_tunnel_"
    assert calls[1][4] == "name=^shopping_cf_named_"
    assert calls[2] == ["docker", "rm", "-f", "aaa111", "bbb222", "ccc333"]
