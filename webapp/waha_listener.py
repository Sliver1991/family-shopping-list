"""WAHA message listener watching a family group for a specific sender and importing via Gemini."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx

from webapp.gemini_parser import DEFAULT_GEMINI_MODEL, parse_grocery_message
from webapp.settings import load_effective_settings
from webapp.vendor.json_io import atomic_write_json, read_json
from webapp.vendor.whatsapp_notifier import (
    NotificationConfig,
    find_waha_group_id,
    get_waha_contact,
    get_waha_group,
    list_waha_chat_messages,
)
from webapp.waha_sync import _wait_or_stop

LISTENER_STATE_FILENAME = "waha_listener_state.json"
MAX_PROCESSED_IDS = 200
MAX_MESSAGE_RETRIES = 3


@dataclass(frozen=True)
class WahaListenerConfig:
    """Configuration for polling a WAHA group for messages from one or more contacts."""

    enabled: bool
    notification: NotificationConfig
    group_name: str
    group_id: str = ""
    sender_name: str = ""
    sender_names: tuple[str, ...] = ()
    sender_ids: tuple[str, ...] = ()
    poll_interval_seconds: float = 5.0
    gemini_model: str = DEFAULT_GEMINI_MODEL
    gemini_custom_rules: str = ""
    gemini_free_api_key: str = ""
    gemini_paid_api_key: str = ""

    def effective_sender_names(self) -> tuple[str, ...]:
        names: list[str] = []
        seen: set[str] = set()
        for raw in (*self.sender_names, self.sender_name):
            cleaned = (raw or "").strip()
            if not cleaned:
                continue
            key = cleaned.casefold()
            if key not in seen:
                seen.add(key)
                names.append(cleaned)
        return tuple(names)

    def sender_label(self) -> str:
        names = self.effective_sender_names()
        if names:
            return ", ".join(names)
        if self.sender_ids:
            return ", ".join(self.sender_ids)
        return ""


def load_waha_listener_config(
    data_dir: Path,
    *,
    group_name_override: str | None = None,
    disabled: bool = False,
) -> WahaListenerConfig | None:
    """Load WAHA listener settings from `<data_dir>/config.json`, legacy `waha.json`, and env vars."""
    if disabled:
        return None

    eff = load_effective_settings(Path(data_dir))
    w = eff["waha"]
    g = eff["gemini"]
    if not eff["has_any_waha_source"] and not group_name_override:
        return None
    if not w["listener_enabled"]:
        return None

    group_name = (group_name_override or "").strip() or w["group_name"]
    group_id = w["group_id"]
    if not group_name and not group_id:
        return None

    sender_names = tuple(w["sender_names"])
    sender_ids = tuple(w["sender_ids"])
    if not sender_names and not sender_ids:
        return None

    notif = NotificationConfig(
        enabled=True,
        provider="waha",
        base_url=w["base_url"],
        api_key=w["api_key"],
        session=w["session"],
        timeout=w["timeout"],
    )
    return WahaListenerConfig(
        enabled=True,
        notification=notif,
        group_name=group_name,
        group_id=group_id,
        sender_name=", ".join(sender_names),
        sender_names=sender_names,
        sender_ids=sender_ids,
        poll_interval_seconds=w["poll_interval_seconds"],
        gemini_model=g["model"],
        gemini_custom_rules=g["custom_rules"],
        gemini_free_api_key=g["free_api_key"],
        gemini_paid_api_key=g["paid_api_key"],
    )


def _expand_jid_variants(jid: str) -> set[str]:
    cleaned = (jid or "").strip()
    if not cleaned:
        return set()
    variants = {cleaned}
    if cleaned.endswith("@s.whatsapp.net"):
        user = cleaned.split("@", 1)[0]
        variants.add(f"{user}@c.us")
    elif cleaned.endswith("@c.us"):
        user = cleaned.split("@", 1)[0]
        variants.add(f"{user}@s.whatsapp.net")
    return variants


async def resolve_group_and_sender(
    cfg: WahaListenerConfig,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[str, set[str]] | None:
    """Resolve the target group ID and all WhatsApp JID/LID identifiers for configured contacts."""
    group_id = cfg.group_id
    if not group_id:
        ok, found = await find_waha_group_id(cfg.notification, cfg.group_name, transport=transport)
        if not ok:
            return None
        group_id = found

    matched_ids: set[str] = set()
    for sid in cfg.sender_ids:
        matched_ids.update(_expand_jid_variants(sid))

    target_names = {name.casefold() for name in cfg.effective_sender_names()}
    if not target_names:
        return (group_id, matched_ids) if matched_ids else None

    ok, group_data = await get_waha_group(cfg.notification, group_id, transport=transport)
    if not ok or not isinstance(group_data, dict):
        return (group_id, matched_ids) if matched_ids else None

    participants = group_data.get("participants")
    if not isinstance(participants, list):
        return (group_id, matched_ids) if matched_ids else None

    for part in participants:
        if not isinstance(part, dict):
            continue
        raw_id = str(part.get("id") or "").strip()
        phone_pn = str(part.get("phoneNumber") or "").strip()
        lookup_id = phone_pn.replace("@s.whatsapp.net", "@c.us") if phone_pn else raw_id
        if not lookup_id:
            continue

        ok_c, contact = await get_waha_contact(cfg.notification, lookup_id, transport=transport)
        if not ok_c or not isinstance(contact, dict):
            continue

        c_name = str(contact.get("name") or "").strip().casefold()
        c_push = str(contact.get("pushname") or contact.get("pushName") or "").strip().casefold()
        if c_name in target_names or c_push in target_names:
            matched_ids.update(_expand_jid_variants(raw_id))
            matched_ids.update(_expand_jid_variants(phone_pn))
            matched_ids.update(_expand_jid_variants(str(contact.get("id") or "")))
            matched_ids.update(_expand_jid_variants(str(contact.get("lid") or "")))
            matched_ids.update(_expand_jid_variants(str(contact.get("phoneNumber") or "")))

    if not matched_ids:
        return None
    return (group_id, matched_ids)


def _message_from_sender(msg: dict[str, Any], sender_ids: set[str]) -> bool:
    if msg.get("fromMe"):
        return False
    participant = str(msg.get("participant") or "").strip()
    if participant and participant in sender_ids:
        return True
    data = msg.get("_data")
    if isinstance(data, dict):
        key = data.get("key")
        if isinstance(key, dict):
            for field in ("participant", "participantAlt"):
                val = str(key.get(field) or "").strip()
                if val and val in sender_ids:
                    return True
    return False


def _load_state(state_path: Path) -> tuple[int, list[str], bool]:
    if not state_path.exists():
        return (0, [], False)
    raw = read_json(state_path, default={})
    if not isinstance(raw, dict):
        return (0, [], False)
    try:
        last_ts = int(raw.get("last_timestamp") or 0)
    except (TypeError, ValueError):
        last_ts = 0
    proc_ids = [str(x) for x in (raw.get("processed_ids") or []) if str(x)]
    return (last_ts, proc_ids[-MAX_PROCESSED_IDS:], True)


def _save_state(state_path: Path, last_ts: int, processed_ids: list[str]) -> None:
    atomic_write_json(
        state_path,
        {
            "last_timestamp": int(last_ts),
            "processed_ids": processed_ids[-MAX_PROCESSED_IDS:],
        },
        indent=2,
        ensure_ascii=False,
        trailing_newline=True,
    )


async def poll_once(
    cfg: WahaListenerConfig,
    *,
    group_id: str,
    sender_ids: set[str],
    data_dir: Path,
    api_base_url: str,
    get_catalog_names: Callable[[], list[str]],
    log: Callable[[str], None] = print,
    parser_fn: Callable[..., Awaitable[list[dict[str, str]]]] = parse_grocery_message,
    waha_transport: httpx.AsyncBaseTransport | None = None,
    api_transport: httpx.AsyncBaseTransport | None = None,
    retry_counts: dict[str, int] | None = None,
) -> int:
    """Execute one poll cycle. Returns the number of shopping messages imported."""
    state_path = Path(data_dir) / LISTENER_STATE_FILENAME
    last_ts, processed_ids, has_state = _load_state(state_path)
    processed_set = set(processed_ids)

    ok, msgs = await list_waha_chat_messages(
        cfg.notification,
        group_id,
        limit=15,
        transport=waha_transport,
    )
    if not ok or not isinstance(msgs, list):
        return 0

    # First run: seed watermark with existing history so old messages aren't imported
    sender_desc = cfg.sender_label()
    if not has_state:
        max_ts = max((int(m.get("timestamp") or 0) for m in msgs), default=0)
        seed_ids = [str(m.get("id") or "") for m in msgs if m.get("id")]
        _save_state(state_path, max_ts, seed_ids)
        log(
            f"[WAHA-Listener] Watching '{cfg.group_name or cfg.group_id}' for new messages from '{sender_desc}'."
        )
        return 0

    ordered = sorted(msgs, key=lambda m: (int(m.get("timestamp") or 0), str(m.get("id") or "")))
    imported_count = 0
    retries = retry_counts if retry_counts is not None else {}

    for msg in ordered:
        msg_id = str(msg.get("id") or "").strip()
        if not msg_id or msg_id in processed_set:
            continue
        try:
            msg_ts = int(msg.get("timestamp") or 0)
        except (TypeError, ValueError):
            msg_ts = 0

        # Skip clearly historical messages older than watermark window (allow 60s skew)
        if last_ts > 0 and msg_ts < last_ts - 60:
            continue

        if not _message_from_sender(msg, sender_ids):
            processed_ids.append(msg_id)
            processed_set.add(msg_id)
            if msg_ts > last_ts:
                last_ts = msg_ts
            _save_state(state_path, last_ts, processed_ids)
            continue

        body = str(msg.get("body") or "").strip()
        if not body:
            processed_ids.append(msg_id)
            processed_set.add(msg_id)
            if msg_ts > last_ts:
                last_ts = msg_ts
            _save_state(state_path, last_ts, processed_ids)
            continue

        try:
            catalog_names = get_catalog_names()
            parser_kwargs: dict[str, Any] = {
                "model": cfg.gemini_model,
                "log": log,
            }
            if cfg.gemini_custom_rules:
                parser_kwargs["custom_rules"] = cfg.gemini_custom_rules
            if cfg.gemini_free_api_key:
                parser_kwargs["free_api_key"] = cfg.gemini_free_api_key
            if cfg.gemini_paid_api_key:
                parser_kwargs["paid_api_key"] = cfg.gemini_paid_api_key
            parsed_items = await parser_fn(
                body,
                catalog_names,
                **parser_kwargs,
            )
            if parsed_items:
                async with httpx.AsyncClient(timeout=15.0, transport=api_transport) as client:
                    resp = await client.post(
                        f"{api_base_url.rstrip('/')}/api/shopping-list/import-json",
                        json={"items": parsed_items, "source": "whatsapp"},
                    )
                    resp.raise_for_status()
                    outcome = resp.json()
                summary = outcome.get("summary") or {}
                log(
                    f"[WAHA-Listener] Parsed {len(parsed_items)} item(s) from {sender_desc} → "
                    f"+{summary.get('added', 0)} added, "
                    f"^{summary.get('updated', 0)} updated, "
                    f"{summary.get('notes_merged', 0)} notes merged"
                )
                imported_count += 1
            else:
                log(f"[WAHA-Listener] Ignored non-shopping message from {sender_desc}.")

            retries.pop(msg_id, None)
            processed_ids.append(msg_id)
            processed_set.add(msg_id)
            if msg_ts > last_ts:
                last_ts = msg_ts
            _save_state(state_path, last_ts, processed_ids)
        except Exception as exc:
            count = retries.get(msg_id, 0) + 1
            retries[msg_id] = count
            log(
                f"[WAHA-Listener] Error processing message ({count}/{MAX_MESSAGE_RETRIES}): "
                f"{type(exc).__name__}: {str(exc)[:180]}"
            )
            if count >= MAX_MESSAGE_RETRIES:
                log(f"[WAHA-Listener] Giving up on message after {MAX_MESSAGE_RETRIES} attempts.")
                retries.pop(msg_id, None)
                processed_ids.append(msg_id)
                processed_set.add(msg_id)
                if msg_ts > last_ts:
                    last_ts = msg_ts
                _save_state(state_path, last_ts, processed_ids)

    return imported_count


def _cfg_fingerprint(cfg: WahaListenerConfig) -> tuple[Any, ...]:
    return (
        cfg.notification.base_url,
        cfg.notification.session,
        cfg.notification.api_key,
        cfg.group_name,
        cfg.group_id,
        cfg.effective_sender_names(),
        cfg.sender_ids,
    )


async def run_waha_message_listener(
    *,
    data_dir: Path,
    api_base_url: str,
    get_catalog_names: Callable[[], list[str]],
    group_name_override: str | None = None,
    disabled: bool = False,
    stop_event: asyncio.Event | None = None,
    log: Callable[[str], None] = print,
    parser_fn: Callable[..., Awaitable[list[dict[str, str]]]] = parse_grocery_message,
    waha_transport: httpx.AsyncBaseTransport | None = None,
    api_transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """Continuously poll WAHA for new shopping messages, reloading Settings live on each cycle."""
    if disabled:
        return

    group_id = ""
    sender_ids: set[str] = set()
    last_fp: tuple[Any, ...] | None = None
    retry_counts: dict[str, int] = {}

    while stop_event is None or not stop_event.is_set():
        cfg = load_waha_listener_config(
            data_dir,
            group_name_override=group_name_override,
            disabled=disabled,
        )
        if cfg is None:
            if last_fp is not None:
                log("[WAHA-Listener] Disabled or incomplete settings; pausing listener.")
                group_id = ""
                sender_ids = set()
                last_fp = None
            if await _wait_or_stop(5.0, stop_event):
                return
            continue

        fp = _cfg_fingerprint(cfg)
        if last_fp is not None and fp != last_fp:
            log("[WAHA-Listener] Config updated; re-resolving group and contacts...")
            group_id = ""
            sender_ids = set()
        last_fp = fp

        if not group_id or not sender_ids:
            resolved = await resolve_group_and_sender(cfg, transport=waha_transport)
            if resolved is None:
                log(
                    f"[WAHA-Listener] Waiting for WAHA group '{cfg.group_name or cfg.group_id}' "
                    f"and contact(s) '{cfg.sender_label()}'..."
                )
                if await _wait_or_stop(10.0, stop_event):
                    return
                continue
            group_id, sender_ids = resolved

        try:
            await poll_once(
                cfg,
                group_id=group_id,
                sender_ids=sender_ids,
                data_dir=data_dir,
                api_base_url=api_base_url,
                get_catalog_names=get_catalog_names,
                log=log,
                parser_fn=parser_fn,
                waha_transport=waha_transport,
                api_transport=api_transport,
                retry_counts=retry_counts,
            )
        except Exception as exc:
            log(f"[WAHA-Listener] Poll error: {type(exc).__name__}: {str(exc)[:180]}")

        if await _wait_or_stop(cfg.poll_interval_seconds, stop_event):
            return
