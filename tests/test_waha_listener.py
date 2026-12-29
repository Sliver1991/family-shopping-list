"""Unit tests for WAHA read helpers, Gemini JSON parser fallback, listener, and JSON import API."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import errors as genai_errors

from webapp.gemini_parser import parse_grocery_message_sync
from webapp.server import create_app
from webapp.vendor.whatsapp_notifier import (
    NotificationConfig,
    get_waha_contact,
    get_waha_group,
    list_waha_chat_messages,
)
from webapp.waha_listener import (
    LISTENER_STATE_FILENAME,
    WahaListenerConfig,
    load_waha_listener_config,
    poll_once,
    resolve_group_and_sender,
)


def _waha_cfg() -> NotificationConfig:
    return NotificationConfig(
        provider="waha",
        base_url="http://127.0.0.1:3000",
        api_key="k",
        session="default",
    )


# ---------------------------------------------------------------------------
# 1. Shared WAHA read helpers
# ---------------------------------------------------------------------------

def test_waha_read_helpers() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/default/groups/123@g.us":
            return httpx.Response(200, json={"id": "123@g.us", "subject": "Family Shopping", "participants": []})
        if req.url.path == "/api/contacts":
            return httpx.Response(200, json={"id": "15550000001@c.us", "name": "Alice", "lid": "1205@lid"})
        if req.url.path == "/api/default/chats/123@g.us/messages":
            return httpx.Response(200, json=[{"id": "m1", "body": "milk"}])
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    cfg = _waha_cfg()

    async def _run() -> None:
        ok_g, grp = await get_waha_group(cfg, "123@g.us", transport=transport)
        assert ok_g is True and isinstance(grp, dict) and grp["subject"] == "Family Shopping"

        ok_c, contact = await get_waha_contact(cfg, "15550000001@c.us", transport=transport)
        assert ok_c is True and isinstance(contact, dict) and contact["name"] == "Alice"

        ok_m, msgs = await list_waha_chat_messages(cfg, "123@g.us", limit=5, transport=transport)
        assert ok_m is True and isinstance(msgs, list) and msgs[0]["body"] == "milk"

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# 2. Structured JSON import endpoint & description merging
# ---------------------------------------------------------------------------

def test_import_json_merge_descriptions_qty_rules_logs_and_ws(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path / "data")
    with TestClient(app) as c:
        # Seed an existing catalog item with notes and an active item with quantity
        milk = c.post("/api/shopping-list", json={"name": "Milk", "quantity": "2L"}).json()["item"]
        c.patch(f"/api/items/{milk['id']}", json={"notes": "3% fat"})

        bread = c.post("/api/shopping-list", json={"name": "Bread"}).json()["item"]

        with c.websocket_connect("/ws") as ws:
            resp = c.post(
                "/api/shopping-list/import-json",
                json={
                    "source": "whatsapp",
                    "items": [
                        {"name": "milk", "quantity": "5", "description": "Organic"},
                        {"name": "Milk", "quantity": "", "description": "3% fat"},  # duplicate substring
                        {"name": "Bread", "quantity": "2", "description": "Sliced"},
                        {"name": "נקניקיות", "quantity": "", "description": "From Market"},
                    ],
                },
            )
            assert resp.status_code == 200
            assert ws.receive_json() == {"type": "state_changed"}

        summary = resp.json()["summary"]
        assert summary == {"added": 1, "updated": 1, "skipped": 2, "notes_merged": 3}

        by_name = {x["name"]: x for x in c.get("/api/shopping-list").json()}
        # Existing non-blank qty preserved ("2L"), new description merged cleanly without dup
        assert by_name["Milk"]["quantity"] == "2L"
        assert by_name["Milk"]["notes"] == "3% fat\nOrganic"
        # Existing blank qty filled with "2", description set
        assert by_name["Bread"]["quantity"] == "2"
        assert by_name["Bread"]["notes"] == "Sliced"
        # Brand new item created with whatsapp source
        assert by_name["נקניקיות"]["quantity"] == ""
        assert by_name["נקניקיות"]["notes"] == "From Market"

        # Bare list JSON format also accepted
        bare = c.post(
            "/api/shopping-list/import-json",
            json=[{"name": "Coffee", "quantity": "1", "description": "Black"}],
        )
        assert bare.status_code == 200
        assert bare.json()["summary"]["added"] == 1

        logs = c.get("/api/logs").json()
        assert any(e["action"] == "added" and e["item_name"] == "נקניקיות" and e["details"] == {"source": "whatsapp"} for e in logs)
        assert any(e["action"] == "added" and e["item_name"] == "Coffee" and e["details"] == {"source": "json"} for e in logs)


# ---------------------------------------------------------------------------
# 3. Gemini structured JSON parser & free -> paid fallback
# ---------------------------------------------------------------------------

def _fake_api_error(code: int, message: str) -> genai_errors.APIError:
    return genai_errors.APIError(code, {"error": {"message": message, "status": message}})


def test_gemini_parser_free_success_and_empty_non_shopping() -> None:
    def make_client(key: str):
        assert key == "free-key"
        resp = SimpleNamespace(
            text=json.dumps(
                {
                    "items": [
                        {"name": "נקניקיות", "quantity": "2", "description": "Market"},
                        {"name": "  ", "quantity": "", "description": ""},
                    ]
                }
            ),
            usage_metadata=None,
        )
        models = MagicMock()
        models.generate_content.return_value = resp
        return SimpleNamespace(models=models)

    parsed = parse_grocery_message_sync(
        "Купи сосиски 2 пачки в Market",
        ["נקניקיות", "חלב"],
        free_api_key="free-key",
        paid_api_key="paid-key",
        client_factory=make_client,
    )
    assert parsed == [{"name": "נקניקיות", "quantity": "2", "description": "Market"}]


def test_gemini_parser_appends_custom_rules() -> None:
    captured_config: list[object] = []

    def make_client(_key: str):
        models = MagicMock()

        def fake_generate(**kwargs):
            captured_config.append(kwargs.get("config"))
            return SimpleNamespace(text=json.dumps({"items": []}), usage_metadata=None)

        models.generate_content.side_effect = fake_generate
        return SimpleNamespace(models=models)

    parse_grocery_message_sync(
        "buy bread",
        ["bread"],
        free_api_key="free-key",
        custom_rules="Map X to Y",
        client_factory=make_client,
    )
    assert captured_config
    sys_inst = str(getattr(captured_config[0], "system_instruction", ""))
    assert "Map X to Y" in sys_inst


def test_gemini_parser_falls_back_from_free_to_paid_on_busy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("webapp.vendor.gemini_client.time.sleep", lambda _s: None)
    used_keys: list[str] = []
    logs: list[str] = []

    def make_client(key: str):
        used_keys.append(key)
        models = MagicMock()
        if key == "free-key":
            models.generate_content.side_effect = _fake_api_error(503, "UNAVAILABLE: model overloaded")
        else:
            models.generate_content.return_value = SimpleNamespace(
                text=json.dumps({"items": [{"name": "לחם", "quantity": "", "description": ""}]}),
                usage_metadata=None,
            )
        return SimpleNamespace(models=models)

    parsed = parse_grocery_message_sync(
        "хлеб",
        ["לחם"],
        free_api_key="free-key",
        paid_api_key="paid-key",
        client_factory=make_client,
        log=logs.append,
    )
    assert parsed == [{"name": "לחם", "quantity": "", "description": ""}]
    assert "free-key" in used_keys and "paid-key" in used_keys
    assert any("falling back to GEMINI_API_KEY_PAID" in line for line in logs)


def test_gemini_parser_does_not_fallback_on_fatal_400() -> None:
    used_keys: list[str] = []

    def make_client(key: str):
        used_keys.append(key)
        models = MagicMock()
        models.generate_content.side_effect = _fake_api_error(400, "INVALID_ARGUMENT")
        return SimpleNamespace(models=models)

    with pytest.raises(genai_errors.APIError):
        parse_grocery_message_sync(
            "milk",
            ["milk"],
            free_api_key="free-key",
            paid_api_key="paid-key",
            client_factory=make_client,
        )
    assert used_keys == ["free-key"]


# ---------------------------------------------------------------------------
# 4. WAHA listener sender resolution, watermark seeding & polling
# ---------------------------------------------------------------------------

def test_load_waha_listener_config_requires_sender(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WAHA_SENDER_NAME", raising=False)
    monkeypatch.delenv("WAHA_LISTENER_ENABLED", raising=False)
    monkeypatch.delenv("WAHA_GROUP_NAME", raising=False)
    monkeypatch.delenv("WAHA_GROUP_ID", raising=False)
    (tmp_path / "waha.json").write_text(
        json.dumps(
            {
                "enabled": True,
                "listener_enabled": True,
                "base_url": "http://127.0.0.1:3000",
                "group_name": "Family Shopping",
            }
        ),
        encoding="utf-8",
    )
    assert load_waha_listener_config(tmp_path) is None


def test_resolve_group_and_sender_matches_sender_lid_and_phone() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/default/groups":
            return httpx.Response(200, json=[{"id": "G1@g.us", "subject": "Family Shopping"}])
        if req.url.path == "/api/default/groups/G1@g.us":
            return httpx.Response(
                200,
                json={
                    "id": "G1@g.us",
                    "participants": [
                        {"id": "bob@lid", "phoneNumber": "15550000001@s.whatsapp.net"},
                        {"id": "alice@lid", "phoneNumber": "15550000002@s.whatsapp.net"},
                    ],
                },
            )
        if req.url.path == "/api/contacts":
            cid = req.url.params.get("contactId")
            if cid == "15550000001@c.us":
                return httpx.Response(200, json={"name": "Bob", "lid": "bob@lid"})
            return httpx.Response(200, json={"name": "Alice", "lid": "alice@lid", "phoneNumber": "15550000002@s.whatsapp.net"})
        return httpx.Response(404)

    cfg = WahaListenerConfig(enabled=True, notification=_waha_cfg(), group_name="Family Shopping", sender_name="Alice")
    res = asyncio.run(resolve_group_and_sender(cfg, transport=httpx.MockTransport(handler)))
    assert res is not None
    gid, sender_ids = res
    assert gid == "G1@g.us"
    assert "alice@lid" in sender_ids
    assert "15550000002@c.us" in sender_ids
    assert "bob@lid" not in sender_ids


def test_poll_once_seeds_history_then_processes_only_target_sender_once(tmp_path: Path) -> None:
    cfg = WahaListenerConfig(enabled=True, notification=_waha_cfg(), group_name="Family Shopping", sender_name="Alice")
    messages_box: dict[str, list[dict]] = {
        "msgs": [
            {"id": "old1", "timestamp": 1000, "participant": "alice@lid", "fromMe": False, "body": "old message"},
        ]
    }
    imported_payloads: list[dict] = []
    parsed_texts: list[str] = []

    def waha_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=messages_box["msgs"])

    def api_handler(req: httpx.Request) -> httpx.Response:
        imported_payloads.append(json.loads(req.content.decode("utf-8")))
        return httpx.Response(200, json={"summary": {"added": 1, "updated": 0, "skipped": 0, "notes_merged": 0}})

    async def fake_parser(text: str, catalog: list[str], **kwargs) -> list[dict[str, str]]:
        parsed_texts.append(text)
        return [{"name": "נקניקיות", "quantity": "", "description": "fresh"}]

    async def _run() -> None:
        # Poll 1 (no state file): seeds watermark, does NOT import old1
        c1 = await poll_once(
            cfg,
            group_id="G1@g.us",
            sender_ids={"alice@lid"},
            data_dir=tmp_path,
            api_base_url="http://127.0.0.1:8765",
            get_catalog_names=lambda: ["נקניקיות"],
            parser_fn=fake_parser,
            waha_transport=httpx.MockTransport(waha_handler),
            api_transport=httpx.MockTransport(api_handler),
        )
        assert c1 == 0
        assert (tmp_path / LISTENER_STATE_FILENAME).is_file()
        assert parsed_texts == []

        # Add 3 new messages: other sender, fromMe, target sender
        messages_box["msgs"].extend(
            [
                {"id": "bob1", "timestamp": 1010, "participant": "bob@lid", "fromMe": False, "body": "other chat"},
                {"id": "me1", "timestamp": 1011, "participant": "alice@lid", "fromMe": True, "body": "my own msg"},
                {"id": "alice2", "timestamp": 1012, "participant": "alice@lid", "fromMe": False, "body": "сосиски"},
            ]
        )

        # Poll 2: imports ONLY alice2
        c2 = await poll_once(
            cfg,
            group_id="G1@g.us",
            sender_ids={"alice@lid"},
            data_dir=tmp_path,
            api_base_url="http://127.0.0.1:8765",
            get_catalog_names=lambda: ["נקניקיות"],
            parser_fn=fake_parser,
            waha_transport=httpx.MockTransport(waha_handler),
            api_transport=httpx.MockTransport(api_handler),
        )
        assert c2 == 1
        assert parsed_texts == ["сосиски"]
        assert imported_payloads == [
            {"items": [{"name": "נקניקיות", "quantity": "", "description": "fresh"}], "source": "whatsapp"}
        ]

        # Poll 3 (same messages): nothing re-processed
        c3 = await poll_once(
            cfg,
            group_id="G1@g.us",
            sender_ids={"alice@lid"},
            data_dir=tmp_path,
            api_base_url="http://127.0.0.1:8765",
            get_catalog_names=lambda: ["נקניקיות"],
            parser_fn=fake_parser,
            waha_transport=httpx.MockTransport(waha_handler),
            api_transport=httpx.MockTransport(api_handler),
        )
        assert c3 == 0
        assert len(imported_payloads) == 1

    asyncio.run(_run())
