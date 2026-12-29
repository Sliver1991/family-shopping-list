"""Async WhatsApp client for local WAHA and GOWA bridges (requires httpx).

Exports: NotificationConfig, is_placeholder_recipient, format_waha_chat_id,
format_gowa_phone, render_message, send_whatsapp_notification,
list_waha_groups, find_waha_group_id, update_waha_group_description,
get_waha_group, get_waha_contact, list_waha_chat_messages.
Inputs: NotificationConfig (via args, JSON file, or env), recipient/group, text/description.
Returns: (ok: bool, result_or_error) tuples without raising network/HTTP exceptions.
"""

from __future__ import annotations

import json
import os
import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx


@dataclass(frozen=True)
class NotificationConfig:
    """Configuration for sending WhatsApp notifications via a local bridge."""

    enabled: bool = True
    provider: str = "waha"
    base_url: str = "http://127.0.0.1:3000"
    api_key: str = ""
    session: str = "default"
    recipient: str = ""
    test_recipient: str = ""
    message: str = ""
    timeout: float = 15.0

    @classmethod
    def load(cls, path: Path) -> "NotificationConfig | None":
        if not path.exists():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"Invalid notification config format in {path}")
        return cls(
            enabled=bool(raw.get("enabled", True)),
            provider=str(raw.get("provider", "waha") or "waha").strip().lower(),
            base_url=str(raw.get("base_url", "http://127.0.0.1:3000") or "http://127.0.0.1:3000").rstrip("/"),
            api_key=str(raw.get("api_key", "") or "").strip(),
            session=str(raw.get("session", "default") or "default").strip(),
            recipient=str(raw.get("recipient", "") or "").strip(),
            test_recipient=str(raw.get("test_recipient", "") or "").strip(),
            message=str(raw.get("message", "") or ""),
            timeout=float(raw.get("timeout", 15.0) or 15.0),
        )

    @classmethod
    def from_env(cls, prefix: str = "WAHA") -> "NotificationConfig":
        """Build a NotificationConfig from environment variables prefixed with `prefix`."""
        p = prefix.rstrip("_")
        raw_timeout = os.environ.get(f"{p}_TIMEOUT", "").strip()
        try:
            timeout = float(raw_timeout) if raw_timeout else 15.0
        except ValueError:
            timeout = 15.0
        return cls(
            provider=(os.environ.get(f"{p}_PROVIDER") or "waha").strip().lower(),
            base_url=(os.environ.get(f"{p}_BASE_URL") or "http://127.0.0.1:3000").strip().rstrip("/"),
            api_key=(os.environ.get(f"{p}_API_KEY") or "").strip(),
            session=(os.environ.get(f"{p}_SESSION") or "default").strip(),
            recipient=(os.environ.get(f"{p}_RECIPIENT") or "").strip(),
            timeout=timeout,
        )


def is_placeholder_recipient(raw: str) -> bool:
    """Return True if a recipient string is empty or still looks like an unfilled placeholder."""
    cleaned = raw.strip()
    if not cleaned:
        return True
    before_at = cleaned.split("@", 1)[0]
    if re.search(r"[A-Za-z]", before_at):
        return True
    digits = re.sub(r"\D+", "", before_at)
    return len(digits) < 7


def format_waha_chat_id(raw_recipient: str) -> str:
    """Normalize a phone number (e.g. '+972-50-123-4567') or chatId to WAHA chatId format."""
    cleaned = raw_recipient.strip()
    if is_placeholder_recipient(cleaned):
        raise ValueError(
            f"Recipient '{raw_recipient}' is not a valid phone number. "
            "Use international format without '+' (e.g. 972501234567)."
        )
    if "@" in cleaned:
        local_part, suffix = cleaned.split("@", 1)
        digits = re.sub(r"\D+", "", local_part)
        return f"{digits}@{suffix}"
    digits = re.sub(r"\D+", "", cleaned)
    return f"{digits}@c.us"


def format_gowa_phone(raw_recipient: str) -> str:
    """Normalize a phone number to GOWA's expected phone JID format."""
    cleaned = raw_recipient.strip()
    if is_placeholder_recipient(cleaned):
        raise ValueError(
            f"Recipient '{raw_recipient}' is not a valid phone number. "
            "Use international format without '+' (e.g. 972501234567)."
        )
    if "@" in cleaned:
        local_part, suffix = cleaned.split("@", 1)
        digits = re.sub(r"\D+", "", local_part)
        return f"{digits}@{suffix}"
    digits = re.sub(r"\D+", "", cleaned)
    return f"{digits}@s.whatsapp.net"


def render_message(template: str, **context: str) -> str:
    """Substitute `{key}` placeholders present in `context` without choking on unmatched braces."""
    result = template
    for key, value in context.items():
        placeholder = "{" + key + "}"
        if placeholder in result:
            result = result.replace(placeholder, str(value))
    return result


async def send_whatsapp_notification(
    config: NotificationConfig,
    *,
    target_recipient: str | None = None,
    message_override: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    **template_vars: str,
) -> tuple[bool, str]:
    """Send a single WhatsApp text message via the configured local bridge.

    Returns `(True, info_message)` on success or `(False, error_message)` on failure.
    Never raises network/HTTP exceptions so callers can continue gracefully.
    """
    raw_target = (target_recipient if target_recipient is not None else config.recipient).strip()
    if is_placeholder_recipient(raw_target):
        return (
            False,
            "Recipient phone number is not configured (expected international digits, e.g. 972501234567).",
        )

    template = message_override if message_override is not None else config.message
    text = render_message(template, **template_vars)

    headers: dict[str, str] = {"Content-Type": "application/json"}
    if config.provider == "waha":
        endpoint = f"{config.base_url}/api/sendText"
        if config.api_key:
            headers["X-Api-Key"] = config.api_key
        chat_id = format_waha_chat_id(raw_target)
        payload = {
            "session": config.session,
            "chatId": chat_id,
            "text": text,
        }
    elif config.provider == "gowa":
        endpoint = f"{config.base_url}/send/message"
        chat_id = format_gowa_phone(raw_target)
        payload = {
            "phone": chat_id,
            "message": text,
        }
    else:
        return (False, f"Unsupported WhatsApp provider: {config.provider!r}")

    try:
        async with httpx.AsyncClient(timeout=config.timeout, transport=transport) as client:
            response = await client.post(endpoint, headers=headers, json=payload)
            if response.status_code >= 400:
                detail = response.text.strip().splitlines()[0][:200] if response.text else ""
                return (
                    False,
                    f"Bridge returned HTTP {response.status_code} from {endpoint}: {detail}",
                )
            return (True, f"Sent WhatsApp message to {chat_id}")
    except httpx.ConnectError:
        return (
            False,
            f"Could not connect to {config.provider.upper()} bridge at {config.base_url}.",
        )
    except httpx.TimeoutException:
        return (False, f"Timed out after {config.timeout:.0f}s contacting {endpoint}.")
    except Exception as exc:
        return (False, f"WhatsApp notification error ({type(exc).__name__}: {exc})")


def _waha_headers(config: NotificationConfig) -> dict[str, str]:
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if config.api_key:
        headers["X-Api-Key"] = config.api_key
    return headers


def _extract_waha_group_id(entry: dict[str, Any], fallback_key: str = "") -> str:
    raw_id = entry.get("id")
    if isinstance(raw_id, str) and raw_id.strip():
        return raw_id.strip()
    if isinstance(raw_id, dict):
        serialized = raw_id.get("_serialized")
        if isinstance(serialized, str) and serialized.strip():
            return serialized.strip()
        user = raw_id.get("user")
        server = raw_id.get("server")
        if isinstance(user, str) and user.strip() and isinstance(server, str) and server.strip():
            return f"{user.strip()}@{server.strip()}"
    for key in ("JID", "jid"):
        val = entry.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return fallback_key.strip()


def _extract_waha_group_name(entry: dict[str, Any]) -> str:
    for key in ("subject", "name", "Name", "Subject"):
        val = entry.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    meta = entry.get("groupMetadata")
    if isinstance(meta, dict):
        subj = meta.get("subject")
        if isinstance(subj, str) and subj.strip():
            return subj.strip()
    return ""


async def list_waha_groups(
    config: NotificationConfig,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[bool, list[dict[str, str]] | str]:
    """Fetch groups from WAHA (`GET /api/{session}/groups`).

    Supports list responses (WEBJS/GOWS) and JID-keyed dict responses (NOWEB).
    Returns `(True, [{"id": ..., "name": ...}, ...])` or `(False, error_message)`.
    """
    if config.provider != "waha":
        return (False, f"Group operations are only supported for WAHA (got {config.provider!r}).")

    session_seg = urllib.parse.quote(config.session, safe="")
    endpoint = f"{config.base_url}/api/{session_seg}/groups"
    headers = _waha_headers(config)

    try:
        async with httpx.AsyncClient(timeout=config.timeout, transport=transport) as client:
            response = await client.get(endpoint, headers=headers)
            if response.status_code >= 400:
                detail = response.text.strip().splitlines()[0][:200] if response.text else ""
                return (
                    False,
                    f"WAHA returned HTTP {response.status_code} from {endpoint}: {detail}",
                )
            payload = response.json()
    except httpx.ConnectError:
        return (False, f"Could not connect to WAHA bridge at {config.base_url}.")
    except httpx.TimeoutException:
        return (False, f"Timed out after {config.timeout:.0f}s contacting {endpoint}.")
    except Exception as exc:
        return (False, f"WAHA list groups error ({type(exc).__name__}: {exc})")

    groups: list[dict[str, str]] = []
    if isinstance(payload, list):
        for entry in payload:
            if not isinstance(entry, dict):
                continue
            gid = _extract_waha_group_id(entry)
            gname = _extract_waha_group_name(entry)
            if gid:
                groups.append({"id": gid, "name": gname})
    elif isinstance(payload, dict):
        for key, entry in payload.items():
            if not isinstance(entry, dict):
                continue
            gid = _extract_waha_group_id(entry, fallback_key=str(key))
            gname = _extract_waha_group_name(entry)
            if gid:
                groups.append({"id": gid, "name": gname})
    else:
        return (False, f"Unexpected WAHA groups payload type: {type(payload).__name__}")

    return (True, groups)


async def find_waha_group_id(
    config: NotificationConfig,
    group_name: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[bool, str]:
    """Find a WAHA group ID by exact case-insensitive group name."""
    target = (group_name or "").strip().casefold()
    if not target:
        return (False, "Group name cannot be empty.")

    ok, result = await list_waha_groups(config, transport=transport)
    if not ok:
        assert isinstance(result, str)
        return (False, result)

    assert isinstance(result, list)
    for group in result:
        if group.get("name", "").strip().casefold() == target:
            return (True, group["id"])

    return (False, f"WhatsApp group '{group_name}' was not found in WAHA session '{config.session}'.")


async def update_waha_group_description(
    config: NotificationConfig,
    *,
    description: str,
    group_id: str | None = None,
    group_name: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[bool, str]:
    """Update a WhatsApp group's description via WAHA (`PUT /api/{session}/groups/{id}/description`).

    Accepts either `group_id` directly or `group_name` (looked up case-insensitively).
    Returns `(True, info_message)` or `(False, error_message)` without raising.
    """
    if config.provider != "waha":
        return (False, f"Group operations are only supported for WAHA (got {config.provider!r}).")

    resolved_id = (group_id or "").strip()
    if not resolved_id:
        if not (group_name or "").strip():
            return (False, "Provide either group_id or group_name.")
        ok, lookup = await find_waha_group_id(config, group_name or "", transport=transport)
        if not ok:
            return (False, lookup)
        resolved_id = lookup

    session_seg = urllib.parse.quote(config.session, safe="")
    group_seg = urllib.parse.quote(resolved_id, safe="")
    endpoint = f"{config.base_url}/api/{session_seg}/groups/{group_seg}/description"
    headers = _waha_headers(config)
    payload = {"description": description}

    try:
        async with httpx.AsyncClient(timeout=config.timeout, transport=transport) as client:
            response = await client.put(endpoint, headers=headers, json=payload)
            if response.status_code >= 400:
                detail = response.text.strip().splitlines()[0][:200] if response.text else ""
                return (
                    False,
                    f"WAHA returned HTTP {response.status_code} from {endpoint}: {detail}",
                )
            label = group_name or resolved_id
            return (True, f"Updated description for WhatsApp group '{label}'")
    except httpx.ConnectError:
        return (False, f"Could not connect to WAHA bridge at {config.base_url}.")
    except httpx.TimeoutException:
        return (False, f"Timed out after {config.timeout:.0f}s contacting {endpoint}.")
    except Exception as exc:
        return (False, f"WAHA update description error ({type(exc).__name__}: {exc})")


async def get_waha_group(
    config: NotificationConfig,
    group_id: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[bool, dict[str, Any] | str]:
    """Fetch full metadata (including participants) for a single WAHA group."""
    if config.provider != "waha":
        return (False, f"Group operations are only supported for WAHA (got {config.provider!r}).")
    cleaned_id = (group_id or "").strip()
    if not cleaned_id:
        return (False, "Group ID cannot be empty.")

    session_seg = urllib.parse.quote(config.session, safe="")
    group_seg = urllib.parse.quote(cleaned_id, safe="")
    endpoint = f"{config.base_url}/api/{session_seg}/groups/{group_seg}"
    try:
        async with httpx.AsyncClient(timeout=config.timeout, transport=transport) as client:
            response = await client.get(endpoint, headers=_waha_headers(config))
            if response.status_code >= 400:
                detail = response.text.strip().splitlines()[0][:200] if response.text else ""
                return (False, f"WAHA returned HTTP {response.status_code} from {endpoint}: {detail}")
            payload = response.json()
            if not isinstance(payload, dict):
                return (False, f"Unexpected WAHA group payload type: {type(payload).__name__}")
            return (True, payload)
    except httpx.ConnectError:
        return (False, f"Could not connect to WAHA bridge at {config.base_url}.")
    except httpx.TimeoutException:
        return (False, f"Timed out after {config.timeout:.0f}s contacting {endpoint}.")
    except Exception as exc:
        return (False, f"WAHA get group error ({type(exc).__name__}: {exc})")


async def get_waha_contact(
    config: NotificationConfig,
    contact_id: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[bool, dict[str, Any] | str]:
    """Fetch contact details (name, pushname, lid, phoneNumber) from WAHA."""
    if config.provider != "waha":
        return (False, f"Contact lookup is only supported for WAHA (got {config.provider!r}).")
    cleaned_id = (contact_id or "").strip()
    if not cleaned_id:
        return (False, "Contact ID cannot be empty.")

    endpoint = f"{config.base_url}/api/contacts"
    try:
        async with httpx.AsyncClient(timeout=config.timeout, transport=transport) as client:
            response = await client.get(
                endpoint,
                params={"contactId": cleaned_id, "session": config.session},
                headers=_waha_headers(config),
            )
            if response.status_code >= 400:
                detail = response.text.strip().splitlines()[0][:200] if response.text else ""
                return (False, f"WAHA returned HTTP {response.status_code} from {endpoint}: {detail}")
            payload = response.json()
            if not isinstance(payload, dict):
                return (False, f"Unexpected WAHA contact payload type: {type(payload).__name__}")
            return (True, payload)
    except httpx.ConnectError:
        return (False, f"Could not connect to WAHA bridge at {config.base_url}.")
    except httpx.TimeoutException:
        return (False, f"Timed out after {config.timeout:.0f}s contacting {endpoint}.")
    except Exception as exc:
        return (False, f"WAHA get contact error ({type(exc).__name__}: {exc})")


async def list_waha_chat_messages(
    config: NotificationConfig,
    chat_id: str,
    *,
    limit: int = 15,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[bool, list[dict[str, Any]] | str]:
    """Fetch recent messages for a WAHA chat or group (`GET /api/{session}/chats/{id}/messages`)."""
    if config.provider != "waha":
        return (False, f"Message listing is only supported for WAHA (got {config.provider!r}).")
    cleaned_id = (chat_id or "").strip()
    if not cleaned_id:
        return (False, "Chat ID cannot be empty.")

    session_seg = urllib.parse.quote(config.session, safe="")
    chat_seg = urllib.parse.quote(cleaned_id, safe="")
    endpoint = f"{config.base_url}/api/{session_seg}/chats/{chat_seg}/messages"
    try:
        async with httpx.AsyncClient(timeout=config.timeout, transport=transport) as client:
            response = await client.get(
                endpoint,
                params={"limit": max(1, int(limit))},
                headers=_waha_headers(config),
            )
            if response.status_code >= 400:
                detail = response.text.strip().splitlines()[0][:200] if response.text else ""
                return (False, f"WAHA returned HTTP {response.status_code} from {endpoint}: {detail}")
            payload = response.json()
            if not isinstance(payload, list):
                return (False, f"Unexpected WAHA messages payload type: {type(payload).__name__}")
            return (True, [entry for entry in payload if isinstance(entry, dict)])
    except httpx.ConnectError:
        return (False, f"Could not connect to WAHA bridge at {config.base_url}.")
    except httpx.TimeoutException:
        return (False, f"Timed out after {config.timeout:.0f}s contacting {endpoint}.")
    except Exception as exc:
        return (False, f"WAHA list messages error ({type(exc).__name__}: {exc})")
