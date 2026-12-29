"""Syncs the current trycloudflare.com URL to a WhatsApp group description via WAHA."""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

import httpx

from webapp.vendor.whatsapp_notifier import NotificationConfig, update_waha_group_description

WAHA_CONFIG_FILENAME = "waha.json"
WAHA_LAST_URL_FILENAME = "waha_last_url.txt"
DEFAULT_RETRY_DELAYS: tuple[float, ...] = (5.0, 10.0, 20.0, 30.0, 60.0)


@dataclass(frozen=True)
class WahaGroupSyncConfig:
    """Settings controlling WAHA group description sync for the public tunnel URL."""

    enabled: bool
    notification: NotificationConfig
    group_name: str
    group_id: str = ""


def _parse_bool(value: object, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lower = value.strip().lower()
        if lower in ("0", "false", "no", "off"):
            return False
        if lower in ("1", "true", "yes", "on"):
            return True
    return default


def load_waha_sync_config(
    data_dir: Path,
    *,
    group_name_override: str | None = None,
    disabled: bool = False,
) -> WahaGroupSyncConfig | None:
    """Load WAHA group sync settings from `<data_dir>/waha.json` and env overrides."""
    if disabled:
        return None

    cfg_path = Path(data_dir) / WAHA_CONFIG_FILENAME
    raw: dict[str, object] = {}
    has_file = cfg_path.is_file()
    if has_file:
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                raw = loaded
        except (OSError, json.JSONDecodeError):
            return None

    env_group_name = os.environ.get("WAHA_GROUP_NAME", "").strip()
    env_group_id = os.environ.get("WAHA_GROUP_ID", "").strip()
    if not has_file and not env_group_name and not env_group_id and not group_name_override:
        return None

    env_enabled = os.environ.get("WAHA_ENABLED", "").strip()
    enabled = _parse_bool(env_enabled, _parse_bool(raw.get("enabled"), True)) if env_enabled else _parse_bool(raw.get("enabled"), True)
    if not enabled:
        return None

    base_url = (
        os.environ.get("WAHA_BASE_URL")
        or str(raw.get("base_url") or "http://127.0.0.1:3000")
    ).strip().rstrip("/")
    api_key = (
        os.environ.get("WAHA_API_KEY")
        if "WAHA_API_KEY" in os.environ
        else str(raw.get("api_key") or "")
    ).strip()
    session = (
        os.environ.get("WAHA_SESSION")
        or str(raw.get("session") or "default")
    ).strip()

    group_name = (
        (group_name_override or "").strip()
        or env_group_name
        or str(raw.get("group_name") or "").strip()
    )
    group_id = env_group_id or str(raw.get("group_id") or "").strip()

    if not group_name and not group_id:
        return None

    raw_timeout = raw.get("timeout", 15.0)
    try:
        timeout = float(raw_timeout) if raw_timeout else 15.0
    except (TypeError, ValueError):
        timeout = 15.0

    notif = NotificationConfig(
        enabled=True,
        provider="waha",
        base_url=base_url,
        api_key=api_key,
        session=session,
        timeout=timeout,
    )
    return WahaGroupSyncConfig(
        enabled=True,
        notification=notif,
        group_name=group_name,
        group_id=group_id,
    )


async def _wait_or_stop(delay: float, stop_event: asyncio.Event | None) -> bool:
    """Sleep for `delay` seconds; return True if `stop_event` fired first."""
    if stop_event is None:
        await asyncio.sleep(delay)
        return False
    if stop_event.is_set():
        return True
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=delay)
        return True
    except asyncio.TimeoutError:
        return False


async def sync_url_to_waha_group(
    public_url: str,
    *,
    data_dir: Path,
    group_name_override: str | None = None,
    disabled: bool = False,
    stop_event: asyncio.Event | None = None,
    log: Callable[[str], None] = print,
    retry_delays: Sequence[float] = DEFAULT_RETRY_DELAYS,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bool:
    """Update the configured WhatsApp group description to `public_url` when it changes.

    Skips redundant updates if `<data_dir>/waha_last_url.txt` already matches `public_url`.
    Retries gracefully on transient WAHA failures (e.g. Docker container still booting).
    Never raises exceptions into the caller.
    """
    cleaned_url = (public_url or "").strip()
    if not cleaned_url:
        return False

    cfg = load_waha_sync_config(
        data_dir,
        group_name_override=group_name_override,
        disabled=disabled,
    )
    if cfg is None:
        return False

    last_url_path = Path(data_dir) / WAHA_LAST_URL_FILENAME
    try:
        if last_url_path.is_file() and last_url_path.read_text(encoding="utf-8").strip() == cleaned_url:
            log(f"[WAHA] Group '{cfg.group_name or cfg.group_id}' already points to {cleaned_url}")
            return True
    except OSError:
        pass

    label = cfg.group_name or cfg.group_id
    attempts = len(retry_delays) + 1
    for attempt in range(attempts):
        if stop_event is not None and stop_event.is_set():
            return False

        ok, msg = await update_waha_group_description(
            cfg.notification,
            description=cleaned_url,
            group_id=cfg.group_id or None,
            group_name=cfg.group_name or None,
            transport=transport,
        )
        if ok:
            try:
                last_url_path.parent.mkdir(parents=True, exist_ok=True)
                last_url_path.write_text(cleaned_url, encoding="utf-8")
            except OSError:
                pass
            log(f"[WAHA] Updated group '{label}' description to {cleaned_url}")
            return True

        if attempt < len(retry_delays):
            delay = retry_delays[attempt]
            log(f"[WAHA] Could not update group '{label}' ({msg}); retrying in {delay:g}s...")
            if await _wait_or_stop(delay, stop_event):
                return False
        else:
            log(f"[WAHA] Failed to update group '{label}' after {attempts} attempts: {msg}")
    return False
