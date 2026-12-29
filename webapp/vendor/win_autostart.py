"""Zero-dependency Windows logon auto-start manager using Scheduled Tasks with HKCU Run fallback.

Exports: RUN_REG_PATH, AutostartStatus, install_autostart, uninstall_autostart, get_autostart_status.
Inputs: task_name, executable Path/str, arguments str, optional working_dir and restart settings.
Returns: (ok, method, message) for install, (removed_task, removed_reg) for uninstall, AutostartStatus for query.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"


@dataclass(frozen=True)
class AutostartStatus:
    """Current Windows auto-start state for a named task/registry entry."""

    scheduled_task: bool
    registry_command: str | None


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _set_run_registry_entry(task_name: str, command_line: str) -> None:
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, task_name, 0, winreg.REG_SZ, command_line)


def _remove_run_registry_entry(task_name: str) -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, task_name)
        return True
    except FileNotFoundError:
        return False


def _get_run_registry_entry(task_name: str) -> str | None:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, task_name)
            return str(val)
    except FileNotFoundError:
        return None


def _has_scheduled_task(task_name: str) -> bool:
    ps = (
        f"if (Get-ScheduledTask -TaskName {_ps_quote(task_name)} "
        "-ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }"
    )
    res = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return res.returncode == 0


def install_autostart(
    task_name: str,
    executable: str | Path,
    arguments: str = "",
    *,
    working_dir: str | Path | None = None,
    restart_count: int = 999,
    restart_interval_minutes: int = 1,
    allow_registry_fallback: bool = True,
) -> tuple[bool, str, str]:
    """Register Windows auto-launch at logon via Scheduled Task (with crash restart) or HKCU Run.

    Returns `(ok, method, message)` where `method` is `'scheduled_task'`, `'registry'`, or `'error'`.
    """
    if sys.platform != "win32":
        return (False, "error", "Auto-start installation is only supported on Windows.")

    exe_str = str(executable)
    arg_str = (arguments or "").strip()
    wd_clause = f" -WorkingDirectory {_ps_quote(str(working_dir))}" if working_dir else ""
    arg_clause = f" -Argument {_ps_quote(arg_str)}" if arg_str else ""

    ps_script = (
        f"$action = New-ScheduledTaskAction -Execute {_ps_quote(exe_str)}{arg_clause}{wd_clause}; "
        "$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name; "
        "$trigger = New-ScheduledTaskTrigger -AtLogOn -User $currentUser; "
        "$settings = New-ScheduledTaskSettingsSet "
        "-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
        "-ExecutionTimeLimit ([TimeSpan]::Zero) "
        f"-RestartCount {int(restart_count)} "
        f"-RestartInterval (New-TimeSpan -Minutes {int(restart_interval_minutes)}) "
        "-MultipleInstances IgnoreNew; "
        f"Register-ScheduledTask -TaskName {_ps_quote(task_name)} "
        "-Action $action -Trigger $trigger -Settings $settings -Force | Out-Null"
    )
    res = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode == 0:
        _remove_run_registry_entry(task_name)
        return (
            True,
            "scheduled_task",
            f"Installed Windows Scheduled Task '{task_name}' "
            "(auto-launch at logon + Windows auto-restart on crash).",
        )

    if not allow_registry_fallback:
        detail = res.stderr.strip() or "Scheduled Task registration failed"
        return (False, "error", detail)

    cmd_line = f'"{exe_str}" {arg_str}'.strip()
    try:
        _set_run_registry_entry(task_name, cmd_line)
        detail = res.stderr.strip() or "access denied"
        return (
            True,
            "registry",
            f"Scheduled Task registration failed ({detail}); "
            f"installed HKCU Run key '{task_name}' instead.",
        )
    except OSError as exc:
        return (False, "error", f"Failed to install auto-start: {exc}")


def uninstall_autostart(task_name: str) -> tuple[bool, bool]:
    """Remove Scheduled Task and/or HKCU Run entry. Returns `(removed_task, removed_registry)`."""
    if sys.platform != "win32":
        return (False, False)

    removed_task = False
    if _has_scheduled_task(task_name):
        ps = f"Unregister-ScheduledTask -TaskName {_ps_quote(task_name)} -Confirm:$false"
        res = subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=False)
        removed_task = res.returncode == 0
    removed_reg = _remove_run_registry_entry(task_name)
    return (removed_task, removed_reg)


def get_autostart_status(task_name: str) -> AutostartStatus:
    """Query whether a Windows Scheduled Task and/or HKCU Run key exists for `task_name`."""
    if sys.platform != "win32":
        return AutostartStatus(scheduled_task=False, registry_command=None)
    return AutostartStatus(
        scheduled_task=_has_scheduled_task(task_name),
        registry_command=_get_run_registry_entry(task_name),
    )
