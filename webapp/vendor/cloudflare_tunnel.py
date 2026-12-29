"""Async Cloudflare Quick/Named Tunnel context managers and Docker cleanup helper (stdlib only).

Exports: TunnelMode, TRYCLOUDFLARE_URL_RE, CloudflareTunnel, NamedCloudflareTunnel, cleanup_docker_tunnels.
Inputs: local_port or tunnel token, mode ('auto'|'docker'|'cloudflared'|'none'), timeouts, Docker options, log fn.
Returns: public_url (str) on async context entry; cleans up process/container on exit.
"""

from __future__ import annotations

import asyncio
import logging
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
from typing import Any, Callable, Literal, Sequence


TunnelMode = Literal["auto", "docker", "cloudflared", "none"]
TRYCLOUDFLARE_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com", re.IGNORECASE)

_logger = logging.getLogger(__name__)


class CloudflareTunnel:
    """Async context manager exposing a local port via Cloudflare Quick Tunnel (Docker or native)."""

    def __init__(
        self,
        *,
        local_port: int,
        mode: TunnelMode = "auto",
        startup_timeout: float = 90.0,
        container_prefix: str = "cf_tunnel_",
        docker_image: str = "cloudflare/cloudflared:latest",
        log: Callable[[str], None] | None = None,
    ) -> None:
        self.local_port = local_port
        self.mode = mode
        self.startup_timeout = startup_timeout
        self.container_prefix = container_prefix
        self.docker_image = docker_image
        self._log = log if log is not None else _logger.info
        self.public_url: str | None = None
        self.container_name: str | None = None
        self._proc: subprocess.Popen[str] | None = None
        self._used_docker = False

    @property
    def process(self) -> subprocess.Popen[str] | None:
        """Underlying cloudflared or Docker subprocess, if running."""
        return self._proc

    @property
    def is_alive(self) -> bool:
        """Return True while the underlying tunnel subprocess is running."""
        return self._proc is not None and self._proc.poll() is None

    def _resolve_backend(self) -> Literal["cloudflared", "docker", "none"]:
        if self.mode == "none":
            return "none"
        if self.mode == "cloudflared":
            if shutil.which("cloudflared") is None:
                raise RuntimeError("cloudflared executable not found on PATH.")
            return "cloudflared"
        if self.mode == "docker":
            if shutil.which("docker") is None:
                raise RuntimeError("docker executable not found on PATH.")
            return "docker"
        if shutil.which("cloudflared") is not None:
            return "cloudflared"
        if shutil.which("docker") is not None:
            return "docker"
        raise RuntimeError(
            "Neither `cloudflared` nor `docker` was found on PATH. "
            "Start Docker Desktop or use mode='none' for localhost-only access."
        )

    async def __aenter__(self) -> str:
        backend = self._resolve_backend()
        if backend == "none":
            self.public_url = f"http://127.0.0.1:{self.local_port}"
            return self.public_url

        if backend == "cloudflared":
            cmd = [
                "cloudflared",
                "tunnel",
                "--no-autoupdate",
                "--url",
                f"http://127.0.0.1:{self.local_port}",
            ]
        else:
            self._used_docker = True
            self.container_name = f"{self.container_prefix}{secrets.token_hex(4)}"
            cmd = [
                "docker",
                "run",
                "--rm",
                "--name",
                self.container_name,
                "--add-host=host.docker.internal:host-gateway",
                self.docker_image,
                "tunnel",
                "--no-autoupdate",
                "--url",
                f"http://host.docker.internal:{self.local_port}",
            ]

        creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creation_flags,
        )

        line_queue: queue.Queue[str | None] = queue.Queue()
        recent_lines: list[str] = []

        def _reader() -> None:
            assert self._proc is not None and self._proc.stdout is not None
            try:
                for line in self._proc.stdout:
                    line_queue.put(line)
            finally:
                line_queue.put(None)

        threading.Thread(target=_reader, daemon=True).start()

        deadline = asyncio.get_running_loop().time() + self.startup_timeout
        if self._used_docker:
            self._log("Starting Cloudflare Quick Tunnel via Docker (may pull image on first run)...")
        else:
            self._log("Starting Cloudflare Quick Tunnel...")

        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                await self.__aexit__(None, None, None)
                tail = " | ".join(recent_lines[-5:])
                raise TimeoutError(
                    f"Timed out waiting {int(self.startup_timeout)}s for trycloudflare.com URL"
                    + (f" ({tail})" if tail else "")
                )

            try:
                line = await asyncio.to_thread(line_queue.get, True, min(remaining, 1.0))
            except queue.Empty:
                continue

            if line is None:
                await self.__aexit__(None, None, None)
                tail = " | ".join(recent_lines[-5:])
                raise RuntimeError(
                    "Cloudflare tunnel process exited before emitting a public URL"
                    + (f": {tail}" if tail else "")
                )

            cleaned = line.strip()
            if cleaned:
                recent_lines.append(cleaned)
                if len(recent_lines) > 25:
                    recent_lines.pop(0)
            match = TRYCLOUDFLARE_URL_RE.search(cleaned)
            if match:
                self.public_url = match.group(0).rstrip("/")
                return self.public_url

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                proc.terminate()
                await asyncio.to_thread(proc.wait, 3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            if proc.stdout is not None:
                try:
                    proc.stdout.close()
                except Exception:
                    pass

        if self._used_docker and self.container_name:
            cname = self.container_name
            self.container_name = None
            creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            try:
                await asyncio.to_thread(
                    subprocess.run,
                    ["docker", "rm", "-f", cname],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=6,
                    check=False,
                    creationflags=creation_flags,
                )
            except Exception:
                pass


class NamedCloudflareTunnel:
    """Async context manager running a Cloudflare Named Tunnel via token (Docker or native)."""

    def __init__(
        self,
        *,
        token: str,
        mode: TunnelMode = "auto",
        container_prefix: str = "cf_named_",
        docker_image: str = "cloudflare/cloudflared:latest",
    ) -> None:
        self.token = (token or "").strip()
        self.mode = mode
        self.container_prefix = container_prefix
        self.docker_image = docker_image
        self.container_name: str | None = None
        self._proc: subprocess.Popen[Any] | None = None
        self._used_docker = False

    @property
    def process(self) -> subprocess.Popen[Any] | None:
        """Underlying cloudflared or Docker subprocess, if running."""
        return self._proc

    @property
    def is_alive(self) -> bool:
        """Return True while the underlying tunnel subprocess is running."""
        return self._proc is not None and self._proc.poll() is None

    def _resolve_backend(self) -> Literal["cloudflared", "docker"]:
        if self.mode == "cloudflared":
            if shutil.which("cloudflared") is None:
                raise RuntimeError("cloudflared executable not found on PATH.")
            return "cloudflared"
        if self.mode == "docker":
            if shutil.which("docker") is None:
                raise RuntimeError("docker executable not found on PATH.")
            return "docker"
        if shutil.which("cloudflared") is not None:
            return "cloudflared"
        if shutil.which("docker") is not None:
            return "docker"
        raise RuntimeError("Neither `cloudflared` nor `docker` was found on PATH.")

    async def __aenter__(self) -> str:
        if not self.token:
            raise RuntimeError(
                "Named tunnel requires a non-empty token (e.g. CLOUDFLARE_TUNNEL_TOKEN)."
            )
        backend = self._resolve_backend()
        if backend == "docker":
            self._used_docker = True
            self.container_name = f"{self.container_prefix}{secrets.token_hex(4)}"
            cmd = [
                "docker",
                "run",
                "--rm",
                "--name",
                self.container_name,
                self.docker_image,
                "tunnel",
                "--no-autoupdate",
                "run",
                "--token",
                self.token,
            ]
        else:
            cmd = [
                "cloudflared",
                "tunnel",
                "--no-autoupdate",
                "run",
                "--token",
                self.token,
            ]

        creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self._proc = subprocess.Popen(cmd, creationflags=creation_flags)
        return "Cloudflare Named Tunnel (configured via Cloudflare Dashboard)"

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                proc.terminate()
                await asyncio.to_thread(proc.wait, 3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

        if self._used_docker and self.container_name:
            cname = self.container_name
            self.container_name = None
            creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            try:
                await asyncio.to_thread(
                    subprocess.run,
                    ["docker", "rm", "-f", cname],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=6,
                    check=False,
                    creationflags=creation_flags,
                )
            except Exception:
                pass


def cleanup_docker_tunnels(
    prefixes: Sequence[str],
    *,
    log: Callable[[str], None] | None = None,
) -> int:
    """Force-remove Docker containers matching any given name prefix. Returns count removed."""
    if shutil.which("docker") is None:
        return 0

    creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    found_ids: list[str] = []
    seen: set[str] = set()

    for prefix in prefixes:
        if not prefix:
            continue
        try:
            res = subprocess.run(
                ["docker", "ps", "-aq", "--filter", f"name=^{prefix}"],
                capture_output=True,
                text=True,
                timeout=6,
                check=False,
                creationflags=creation_flags,
            )
            if res.returncode != 0:
                continue
            for line in res.stdout.splitlines():
                cid = line.strip()
                if cid and cid not in seen:
                    seen.add(cid)
                    found_ids.append(cid)
        except (subprocess.SubprocessError, OSError):
            return 0

    if not found_ids:
        return 0

    if log is not None:
        log(f"Removing {len(found_ids)} stale tunnel Docker container(s)...")
    try:
        subprocess.run(
            ["docker", "rm", "-f", *found_ids],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
            creationflags=creation_flags,
        )
    except (subprocess.SubprocessError, OSError):
        return 0
    return len(found_ids)
