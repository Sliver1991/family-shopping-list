"""Windows runtime helpers: env lookup, stdin detection, UTF-8 stdio, and Proactor disconnect filter (stdlib only).

Exports: get_env_var, has_interactive_stdin, configure_utf8_stdio, install_proactor_disconnect_filter.
Inputs: variable name/default/flags, optional stdio options, optional asyncio event loop.
Returns: str | None for get_env_var, bool for stdin check, None for stdio/filter setup.
"""

from __future__ import annotations

import asyncio
import os
import sys
from typing import Any


def get_env_var(
    name: str,
    default: str | None = None,
    *,
    required: bool = False,
    cache_in_environ: bool = True,
) -> str | None:
    """Read an env var from process env, falling back to Windows HKCU/HKLM registry on nt."""
    val = os.environ.get(name, "").strip()
    if val:
        return val

    if os.name == "nt":
        try:
            import winreg

            for root, subkey in (
                (winreg.HKEY_CURRENT_USER, r"Environment"),
                (
                    winreg.HKEY_LOCAL_MACHINE,
                    r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
                ),
            ):
                try:
                    with winreg.OpenKey(root, subkey) as reg_key:
                        reg_val, _ = winreg.QueryValueEx(reg_key, name)
                        if isinstance(reg_val, str) and reg_val.strip():
                            cleaned = reg_val.strip()
                            if cache_in_environ:
                                os.environ[name] = cleaned
                            return cleaned
                except OSError:
                    continue
        except Exception:
            pass

    if required:
        raise RuntimeError(f"Required environment variable '{name}' is not set.")
    return default


def has_interactive_stdin() -> bool:
    """Return True only when stdin is attached to a real interactive console/TTY.

    On Windows, `subprocess.DEVNULL` (`NUL`) is a character device so `sys.stdin.isatty()`
    can erroneously return True even with no console attached; `GetConsoleMode` avoids that.
    """
    if sys.stdin is None or getattr(sys.stdin, "closed", False):
        return False
    if sys.platform == "win32":
        try:
            import ctypes

            std_input_handle = -10
            handle = ctypes.windll.kernel32.GetStdHandle(std_input_handle)
            if handle in (0, -1):
                return False
            mode = ctypes.c_uint()
            return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)))
        except Exception:
            return False
    try:
        return bool(getattr(sys.stdin, "isatty", lambda: False)())
    except Exception:
        return False


def configure_utf8_stdio(
    *,
    include_stdin: bool = False,
    line_buffering: bool | None = None,
) -> None:
    """Reconfigure stdout/stderr (and optionally stdin) to UTF-8 with replacement errors."""
    streams = (sys.stdout, sys.stderr, sys.stdin) if include_stdin else (sys.stdout, sys.stderr)
    for stream in streams:
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        kwargs: dict[str, Any] = {"encoding": "utf-8", "errors": "replace"}
        if line_buffering is not None and stream is not sys.stdin:
            kwargs["line_buffering"] = line_buffering
        try:
            reconfigure(**kwargs)
        except (OSError, ValueError):
            pass


def install_proactor_disconnect_filter(loop: asyncio.AbstractEventLoop | None = None) -> None:
    """Silence harmless Windows ProactorEventLoop WinError 10054 disconnect noise."""
    if sys.platform != "win32":
        return

    target_loop = loop if loop is not None else asyncio.get_running_loop()

    def _handler(active_loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        exc = context.get("exception")
        if (
            isinstance(exc, ConnectionResetError)
            and getattr(exc, "winerror", None) == 10054
            and (
                "_call_connection_lost" in str(context.get("message", ""))
                or "_call_connection_lost" in str(context.get("handle", ""))
            )
        ):
            return
        active_loop.default_exception_handler(context)

    target_loop.set_exception_handler(_handler)
