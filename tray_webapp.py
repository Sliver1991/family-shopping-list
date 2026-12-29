"""Invisible Windows system-tray supervisor for the Family Shopping List web app.

Features:
- Runs invisibly in the system tray via pythonw.exe (single-instance guarded).
- Right-click tray menu has three items: "Copy URL" (copies the trycloudflare.com URL),
  "Log Window" (auto-refreshing), and "Close Server".
- Double-clicking the tray icon opens the local URL (e.g. http://127.0.0.1:8765).
- Automatically restarts run_webapp.py on crash or tunnel exit with backoff.
- Optional Windows auto-launch + Windows-level auto-restart via Scheduled Task (HKCU Run fallback).
"""

from __future__ import annotations

import argparse
import os
import re
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Callable, Sequence

import psutil
from PyQt6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

PROJECT_DIR = Path(__file__).resolve().parent
DATA_DIR = PROJECT_DIR / "data"
LOG_FILE = DATA_DIR / "webapp.log"
MAX_LOG_BYTES = 2 * 1024 * 1024

INSTANCE_KEY = "FamilyShoppingListTray_v1"
AUTOSTART_TASK_NAME = "FamilyShoppingListWebApp"
RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"

_LOCAL_URL_RE = re.compile(r"Local URL:\s*(https?://\S+)", re.IGNORECASE)
_UVICORN_URL_RE = re.compile(r"Uvicorn running on\s*(https?://\S+)", re.IGNORECASE)
_PUBLIC_URL_RE = re.compile(r"Public URL:\s*(https://\S+)", re.IGNORECASE)
_TIMESTAMP_PREFIX_RE = re.compile(r"^\[\d{2}:\d{2}:\d{2}\]")
_BACKOFF_STEPS = (3, 5, 10, 15, 30)
DOCKER_TUNNEL_PREFIXES = ("shopping_cf_tunnel_", "shopping_cf_named_")


def _normalize_local_url(url: str) -> str:
    cleaned = (url or "").strip().rstrip("/")
    cleaned = cleaned.replace("://0.0.0.0:", "://127.0.0.1:")
    cleaned = cleaned.replace("://[::]:", "://127.0.0.1:")
    return cleaned

from webapp.vendor.cloudflare_tunnel import TRYCLOUDFLARE_URL_RE, cleanup_docker_tunnels
from webapp.vendor.win_autostart import (
    get_autostart_status,
    install_autostart as _install_win_autostart,
    uninstall_autostart as _uninstall_win_autostart,
)


def _resolve_python_exe(*, windowless: bool) -> Path:
    exe = Path(sys.executable)
    target_name = "pythonw.exe" if windowless else "python.exe"
    candidate = exe.with_name(target_name)
    if candidate.is_file():
        return candidate
    return exe


def _format_log_line(line: str) -> str:
    cleaned = line.rstrip("\r\n")
    if not cleaned:
        return ""
    if _TIMESTAMP_PREFIX_RE.match(cleaned):
        return cleaned
    stamp = datetime.now().strftime("%H:%M:%S")
    return f"[{stamp}] {cleaned}"


def create_tray_icon(status: str = "starting") -> QIcon:
    """Render a crisp 64x64 rounded shopping-cart icon with a corner status dot."""
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Rounded blue background
    bg_path = QPainterPath()
    bg_path.addRoundedRect(QRectF(2, 2, size - 4, size - 4), 14, 14)
    painter.fillPath(bg_path, QColor("#2563eb"))

    # White shopping cart glyph
    pen = QPen(QColor("#ffffff"))
    pen.setWidthF(4.2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)

    cart = QPainterPath()
    cart.moveTo(10, 15)
    cart.lineTo(17, 15)
    cart.lineTo(22, 39)
    cart.lineTo(47, 39)
    cart.lineTo(52, 21)
    cart.lineTo(19, 21)
    painter.drawPath(cart)

    # Wheels
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#ffffff"))
    painter.drawEllipse(QPointF(26, 48), 3.6, 3.6)
    painter.drawEllipse(QPointF(44, 48), 3.6, 3.6)

    # Corner status dot
    dot_colors = {
        "running": "#22c55e",
        "starting": "#f59e0b",
        "restarting": "#f59e0b",
        "stopped": "#94a3b8",
    }
    dot_color = QColor(dot_colors.get(status, "#94a3b8"))
    painter.setBrush(QColor("#ffffff"))
    painter.drawEllipse(QPointF(52, 13), 8.5, 8.5)
    painter.setBrush(dot_color)
    painter.drawEllipse(QPointF(52, 13), 6.2, 6.2)

    painter.end()
    return QIcon(pixmap)


def _cleanup_stale_run_webapp(target_script: Path, log_fn: Callable[[str], None]) -> int:
    """Terminate any orphaned previous ``run_webapp.py`` processes from this project."""
    target_norm = str(target_script.resolve()).casefold()
    my_pid = os.getpid()
    cleaned = 0

    for proc in psutil.process_iter(["pid", "cmdline"]):
        try:
            pid = int(proc.info["pid"])
            if pid == my_pid:
                continue
            cmdline = proc.info.get("cmdline") or []
            matched = False
            for arg in cmdline:
                if not arg:
                    continue
                try:
                    resolved = str(Path(arg).resolve()).casefold()
                except (OSError, ValueError):
                    continue
                if resolved == target_norm:
                    matched = True
                    break
            if not matched:
                continue

            log_fn(f"[Supervisor] Stopping previous Family Shopping List server (PID {pid}) to free port...")
            children = proc.children(recursive=True)
            for child in children:
                try:
                    child.terminate()
                except psutil.Error:
                    pass
            proc.terminate()
            _, alive = psutil.wait_procs([*children, proc], timeout=3.0)
            for p in alive:
                try:
                    p.kill()
                except psutil.Error:
                    pass
            cleaned += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
            continue
    return cleaned


def _cleanup_stale_docker_tunnels(
    prefixes: Sequence[str],
    log_fn: Callable[[str], None],
) -> int:
    """Remove leftover Family Shopping List Cloudflare tunnel Docker containers by name prefix."""
    return cleanup_docker_tunnels(
        prefixes,
        log=lambda msg: log_fn(f"[Supervisor] {msg}"),
    )


class ServerSupervisor(QObject):
    """Runs run_webapp.py as a hidden child process with auto-restart and live log streaming."""

    log_line = pyqtSignal(str)
    status_changed = pyqtSignal(str, str)  # (status, public_url)
    url_changed = pyqtSignal(str)

    def __init__(
        self,
        command: list[str] | None = None,
        *,
        log_file: Path = LOG_FILE,
        backoff_steps: Sequence[int | float] = _BACKOFF_STEPS,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._custom_command = command
        self._is_default_command = False
        self.log_file = Path(log_file)
        self._backoff_steps = tuple(backoff_steps) if backoff_steps else (3,)
        self._stop_event = threading.Event()
        self._proc_lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None
        self.public_url: str = ""
        self.local_url: str = ""
        self.status: str = "stopped"
        self.tunnel_disabled: bool = False

    def build_command(self, passthrough_args: Sequence[str]) -> list[str]:
        py = _resolve_python_exe(windowless=False)
        return [str(py), "-u", str(PROJECT_DIR / "run_webapp.py"), *passthrough_args]

    def configure_args(self, passthrough_args: Sequence[str]) -> None:
        args_list = list(passthrough_args)
        for i, tok in enumerate(args_list):
            if tok == "--tunnel" and i + 1 < len(args_list) and args_list[i + 1] == "none":
                self.tunnel_disabled = True
            elif tok == "--tunnel=none":
                self.tunnel_disabled = True
        self._custom_command = self.build_command(args_list)
        self._is_default_command = True

    def _rotate_log_if_needed(self) -> None:
        try:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            if self.log_file.exists() and self.log_file.stat().st_size > MAX_LOG_BYTES:
                backup = self.log_file.with_suffix(".log.old")
                if backup.exists():
                    backup.unlink(missing_ok=True)
                self.log_file.replace(backup)
        except OSError:
            pass

    def _emit_log(self, raw_line: str) -> None:
        formatted = _format_log_line(raw_line)
        if not formatted:
            return
        try:
            with self.log_file.open("a", encoding="utf-8") as fh:
                fh.write(formatted + "\n")
        except OSError:
            pass
        self.log_line.emit(formatted)

    def _set_status(self, status: str) -> None:
        self.status = status
        self.status_changed.emit(status, self.public_url)

    def _scan_urls(self, line: str) -> None:
        pub_match = _PUBLIC_URL_RE.search(line)
        if pub_match:
            url = pub_match.group(1).rstrip("/")
            if url != self.public_url:
                self.public_url = url
                self.url_changed.emit(url)
            self._set_status("running")
            return

        cf_match = TRYCLOUDFLARE_URL_RE.search(line)
        if cf_match:
            url = cf_match.group(0).rstrip("/")
            if not self.public_url or not self.public_url.startswith(url):
                self.public_url = url
                self.url_changed.emit(url)
            self._set_status("running")
            return

        local_match = _LOCAL_URL_RE.search(line) or _UVICORN_URL_RE.search(line)
        if local_match:
            normalized = _normalize_local_url(local_match.group(1))
            changed = normalized != self.local_url
            self.local_url = normalized
            if self.tunnel_disabled and not self.public_url:
                if changed:
                    self.url_changed.emit(self.local_url)
                self._set_status("running")
            elif changed and self.status == "starting":
                self._set_status(self.status)

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        if self._custom_command is None:
            self.configure_args([])
        self._stop_event.clear()
        self._rotate_log_if_needed()
        self._thread = threading.Thread(target=self._run_loop, name="WebAppSupervisor", daemon=True)
        self._thread.start()

    def _run_loop(self) -> None:
        assert self._custom_command is not None
        attempt = 0

        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}
        creation_flags = 0
        if sys.platform == "win32":
            creation_flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP

        while not self._stop_event.is_set():
            self.public_url = ""
            self._set_status("starting" if attempt == 0 else "restarting")
            if self._is_default_command:
                _cleanup_stale_run_webapp(PROJECT_DIR / "run_webapp.py", self._emit_log)
                _cleanup_stale_docker_tunnels(DOCKER_TUNNEL_PREFIXES, self._emit_log)
            self._emit_log("[Supervisor] Starting server...")
            started_at = time.monotonic()

            try:
                proc = subprocess.Popen(
                    self._custom_command,
                    cwd=str(PROJECT_DIR),
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=creation_flags,
                )
            except OSError as exc:
                self._emit_log(f"[Supervisor] Failed to launch server: {exc}")
                delay = self._backoff_steps[min(attempt, len(self._backoff_steps) - 1)]
                attempt += 1
                if self._stop_event.wait(delay):
                    break
                continue

            with self._proc_lock:
                self._proc = proc

            if proc.stdout is not None:
                for line in proc.stdout:
                    cleaned = line.rstrip("\r\n")
                    if cleaned:
                        self._emit_log(cleaned)
                        self._scan_urls(cleaned)
                try:
                    proc.stdout.close()
                except OSError:
                    pass

            code = proc.wait()
            with self._proc_lock:
                if self._proc is proc:
                    self._proc = None

            if self._stop_event.is_set():
                break

            uptime = time.monotonic() - started_at
            if uptime >= 60.0:
                attempt = 0
            delay = self._backoff_steps[min(attempt, len(self._backoff_steps) - 1)]
            attempt += 1
            self.public_url = ""
            self._set_status("restarting")
            self._emit_log(f"[Supervisor] Server exited with code {code}. Restarting in {delay}s...")
            if self._stop_event.wait(delay):
                break

        self.public_url = ""
        self._set_status("stopped")
        self._emit_log("[Supervisor] Server stopped.")

    def _terminate_tree(self, proc: subprocess.Popen[str]) -> None:
        if proc.poll() is not None:
            return
        if sys.platform == "win32":
            try:
                proc.send_signal(signal.CTRL_BREAK_EVENT)
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass
        else:
            try:
                proc.terminate()
            except Exception:
                pass

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return
            time.sleep(0.1)

        # Force kill remaining descendants + process
        try:
            parent = psutil.Process(proc.pid)
            children = parent.children(recursive=True)
            for child in children:
                try:
                    child.terminate()
                except psutil.Error:
                    pass
            _, alive = psutil.wait_procs(children, timeout=2.0)
            for child in alive:
                try:
                    child.kill()
                except psutil.Error:
                    pass
            parent.kill()
        except psutil.Error:
            try:
                proc.kill()
            except Exception:
                pass

    def stop(self) -> None:
        self._stop_event.set()
        with self._proc_lock:
            proc = self._proc
        if proc is not None:
            self._terminate_tree(proc)
        if self._is_default_command:
            _cleanup_stale_docker_tunnels(DOCKER_TUNNEL_PREFIXES, self._emit_log)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=6.0)
        self._set_status("stopped")

    def preferred_local_url(self) -> str:
        return _normalize_local_url(self.local_url) if self.local_url else ""

    def preferred_public_url(self) -> str:
        return self.public_url

    def preferred_open_url(self) -> str:
        if self.public_url:
            return self.public_url
        if self.tunnel_disabled and self.local_url:
            return self.local_url
        return ""


class LogWindow(QMainWindow):
    """Auto-refreshing log viewer that hides to the system tray when closed or minimized."""

    def __init__(self, supervisor: ServerSupervisor, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.supervisor = supervisor
        self.setWindowTitle("Family Shopping List — Server Logs")
        self.setMinimumSize(680, 440)
        self.setWindowIcon(create_tray_icon(supervisor.status))

        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        self.status_label = QLabel("Starting...")
        self.status_label.setStyleSheet("font-weight: 600;")
        top_bar.addWidget(self.status_label)

        self.url_label = QLabel("Waiting for trycloudflare URL...")
        self.url_label.setOpenExternalLinks(True)
        self.url_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        top_bar.addWidget(self.url_label, stretch=1)

        self.copy_btn = QPushButton("Copy URL")
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(self._copy_url)
        top_bar.addWidget(self.copy_btn)

        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(self._clear_logs)
        top_bar.addWidget(self.clear_btn)

        self.hide_btn = QPushButton("Minimize to Tray")
        self.hide_btn.clicked.connect(self.hide)
        top_bar.addWidget(self.hide_btn)

        layout.addLayout(top_bar)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)
        font = QFont("Consolas")
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setPointSize(9)
        self.log_view.setFont(font)
        self.log_view.setStyleSheet(
            "QPlainTextEdit { background-color: #0f172a; color: #e2e8f0; "
            "border: 1px solid #334155; border-radius: 6px; padding: 6px; }"
        )
        layout.addWidget(self.log_view, stretch=1)

        self.setCentralWidget(central)

        supervisor.log_line.connect(self.append_log_line)
        supervisor.status_changed.connect(self.update_status)

    def append_log_line(self, line: str) -> None:
        sb = self.log_view.verticalScrollBar()
        at_bottom = sb.value() >= sb.maximum() - 24
        self.log_view.appendPlainText(line)
        if at_bottom:
            sb.setValue(sb.maximum())

    def update_status(self, status: str, public_url: str) -> None:
        labels = {
            "starting": "Starting...",
            "running": "Running",
            "restarting": "Restarting...",
            "stopped": "Stopped",
        }
        self.status_label.setText(labels.get(status, status.title()))
        self.setWindowIcon(create_tray_icon(status))

        display_url = public_url or (
            self.supervisor.local_url if self.supervisor.tunnel_disabled else ""
        )
        if display_url:
            self.url_label.setText(f'<a href="{display_url}">{display_url}</a>')
            self.copy_btn.setEnabled(True)
        else:
            wait_text = (
                "Starting local server..."
                if self.supervisor.tunnel_disabled
                else "Waiting for trycloudflare URL..."
            )
            self.url_label.setText(wait_text)
            self.copy_btn.setEnabled(False)

    def _copy_url(self) -> None:
        url = self.supervisor.preferred_open_url()
        if url:
            QApplication.clipboard().setText(url)

    def _clear_logs(self) -> None:
        self.log_view.clear()

    def show_and_focus(self) -> None:
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        event.ignore()
        self.hide()

    def changeEvent(self, event) -> None:  # type: ignore[override]
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized():
            self.hide()
            return
        super().changeEvent(event)


def build_tray_controller(
    app: QApplication,
    supervisor: ServerSupervisor,
) -> tuple[QSystemTrayIcon, LogWindow, QMenu]:
    """Create the tray icon, right-click menu (Copy URL / Log Window / Close Server), and log window."""
    app.setQuitOnLastWindowClosed(False)
    log_window = LogWindow(supervisor)

    tray = QSystemTrayIcon(create_tray_icon("starting"), app)
    tray.setToolTip("Family Shopping List — Starting...")

    menu = QMenu()

    act_copy_url = QAction("Copy URL", menu)
    act_copy_url.setEnabled(bool(supervisor.preferred_public_url()))

    def _copy_public_url() -> None:
        url = supervisor.preferred_public_url()
        if url:
            QApplication.clipboard().setText(url)
            tray.showMessage(
                "Family Shopping List",
                f"Copied Cloudflare URL to clipboard\n{url}",
                QSystemTrayIcon.MessageIcon.Information,
                2500,
            )
        else:
            tray.showMessage(
                "Family Shopping List",
                "Cloudflare URL is not ready yet — try again in a moment.",
                QSystemTrayIcon.MessageIcon.Information,
                3000,
            )

    act_copy_url.triggered.connect(_copy_public_url)
    menu.addAction(act_copy_url)

    act_logs = QAction("Log Window", menu)
    act_logs.triggered.connect(log_window.show_and_focus)
    menu.addAction(act_logs)

    act_close = QAction("Close Server", menu)

    def _close_server() -> None:
        act_close.setEnabled(False)
        supervisor.stop()
        tray.hide()
        app.quit()

    act_close.triggered.connect(_close_server)
    menu.addAction(act_close)

    tray.setContextMenu(menu)

    def _on_activated(reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            url = supervisor.preferred_local_url()
            if url:
                webbrowser.open(url)
            else:
                tray.showMessage(
                    "Family Shopping List",
                    "Local server is still starting — try again in a moment.",
                    QSystemTrayIcon.MessageIcon.Information,
                    3000,
                )

    tray.activated.connect(_on_activated)

    def _on_status(status: str, public_url: str) -> None:
        tray.setIcon(create_tray_icon(status))
        act_copy_url.setEnabled(bool(public_url))
        url = public_url or (supervisor.local_url if supervisor.tunnel_disabled else "")
        if url:
            tray.setToolTip(f"Family Shopping List — {status.title()}\n{url}")
        else:
            tray.setToolTip(f"Family Shopping List — {status.title()}")

    supervisor.status_changed.connect(_on_status)
    return tray, log_window, menu


# ---------------------------------------------------------------------------
# Windows Auto-Launch & Windows-Level Auto-Restart
# ---------------------------------------------------------------------------

def _build_autostart_target(passthrough_args: Sequence[str]) -> tuple[str, str]:
    pyw = str(_resolve_python_exe(windowless=True))
    script = str(PROJECT_DIR / "tray_webapp.py")
    args = " ".join(subprocess.list2cmdline([a]) for a in [script, *passthrough_args])
    return pyw, args


def install_autostart(passthrough_args: Sequence[str]) -> int:
    pyw, arg_str = _build_autostart_target(passthrough_args)
    ok, _method, message = _install_win_autostart(
        AUTOSTART_TASK_NAME,
        pyw,
        arg_str,
        working_dir=PROJECT_DIR,
    )
    if ok:
        print(message)
        print(f"  Command: {pyw} {arg_str}")
        return 0
    print(message, file=sys.stderr)
    return 1


def uninstall_autostart() -> int:
    if sys.platform != "win32":
        print("Auto-start removal is only supported on Windows.", file=sys.stderr)
        return 1
    removed_task, removed_reg = _uninstall_win_autostart(AUTOSTART_TASK_NAME)
    if removed_task or removed_reg:
        print(f"Removed auto-start entries (task={removed_task}, registry={removed_reg}).")
    else:
        print("No auto-start entry was installed.")
    return 0


def print_autostart_status() -> int:
    if sys.platform != "win32":
        print("Auto-start status is only supported on Windows.", file=sys.stderr)
        return 1
    status = get_autostart_status(AUTOSTART_TASK_NAME)
    print(f"Scheduled Task ({AUTOSTART_TASK_NAME}): {'ENABLED' if status.scheduled_task else 'not installed'}")
    print(f"HKCU Run key ({AUTOSTART_TASK_NAME}):   {status.registry_command if status.registry_command else 'not installed'}")
    return 0


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

def _notify_existing_instance() -> bool:
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE_KEY)
    if sock.waitForConnected(250):
        sock.write(b"SHOW_LOGS")
        sock.flush()
        sock.waitForBytesWritten(250)
        sock.disconnectFromServer()
        return True
    return False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="System-tray supervisor for the Family Shopping List web app.",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--install-autostart",
        action="store_true",
        help="Register Windows auto-launch at logon (with auto-restart).",
    )
    group.add_argument(
        "--uninstall-autostart",
        action="store_true",
        help="Remove Windows auto-launch registration.",
    )
    group.add_argument(
        "--autostart-status",
        action="store_true",
        help="Show current Windows auto-launch status.",
    )
    parser.add_argument(
        "--show-logs",
        action="store_true",
        help="Open the log window immediately on startup.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args, passthrough = parser.parse_known_args(argv)

    if args.install_autostart:
        return install_autostart(passthrough)
    if args.uninstall_autostart:
        return uninstall_autostart()
    if args.autostart_status:
        return print_autostart_status()

    app = QApplication(sys.argv[:1])
    app.setApplicationName("Family Shopping List")

    if _notify_existing_instance():
        return 0

    QLocalServer.removeServer(INSTANCE_KEY)
    ipc_server = QLocalServer(app)
    ipc_server.listen(INSTANCE_KEY)

    supervisor = ServerSupervisor(parent=app)
    supervisor.configure_args(passthrough)
    tray, log_window, _menu = build_tray_controller(app, supervisor)

    def _on_new_connection() -> None:
        conn = ipc_server.nextPendingConnection()
        if conn is None:
            return
        conn.waitForReadyRead(200)
        payload = bytes(conn.readAll()).decode("utf-8", errors="ignore").strip()
        if payload == "SHOW_LOGS":
            log_window.show_and_focus()
        conn.close()

    ipc_server.newConnection.connect(_on_new_connection)
    app.aboutToQuit.connect(supervisor.stop)

    tray.show()
    if args.show_logs:
        log_window.show_and_focus()
    supervisor.start()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
