"""Tests for unified Settings API, config.json persistence, dynamic translation rules, and multi-contact WAHA listener."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from webapp.server import create_app
from webapp.settings import CONFIG_FILENAME, DEFAULT_TRANSLATIONS, load_effective_settings
from webapp.translator import translate_item_name
from webapp.waha_listener import (
    WahaListenerConfig,
    load_waha_listener_config,
    resolve_group_and_sender,
    run_waha_message_listener,
)


def _clear_waha_gemini_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "WAHA_ENABLED",
        "WAHA_LISTENER_ENABLED",
        "WAHA_BASE_URL",
        "WAHA_API_KEY",
        "WAHA_SESSION",
        "WAHA_GROUP_NAME",
        "WAHA_GROUP_ID",
        "WAHA_SENDER_NAME",
        "WAHA_SENDER_NAMES",
        "GEMINI_API_KEY",
        "GEMINI_API_KEY_PAID",
        "GEMINI_MODEL",
        "GEMINI_CUSTOM_RULES",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("webapp.settings.get_env_var", lambda _name: None)


def test_default_settings_and_state_translations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_waha_gemini_env(monkeypatch)
    app = create_app(data_dir=tmp_path / "data")
    with TestClient(app) as c:
        resp = c.get("/api/settings")
        assert resp.status_code == 200
        data = resp.json()
        assert data["translations"] == DEFAULT_TRANSLATIONS
        assert data["config"]["waha"]["enabled"] is False
        assert data["config"]["waha"]["listener_enabled"] is False
        assert data["config"]["waha"]["sender_names"] == []
        assert any(l["code"] == "en" and l["short"] == "Eng" for l in data["languages"])
        assert any(l["code"] == "he" and l["short"] == "He" for l in data["languages"])
        assert any(l["code"] == "ru" and l["short"] == "Ru" for l in data["languages"])
        assert c.get("/api/state").json()["translations"] == DEFAULT_TRANSLATIONS


def test_legacy_waha_json_migration_and_secret_masking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_waha_gemini_env(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "env-gemini-secret")
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    (data_dir / "waha.json").write_text(
        json.dumps(
            {
                "enabled": True,
                "listener_enabled": True,
                "base_url": "http://127.0.0.1:3000",
                "api_key": "super-secret-waha-key",
                "session": "family",
                "group_name": "Magazin",
                "sender_name": "אבא",
                "poll_interval_seconds": 7,
                "gemini_model": "gemini-3.5-flash-lite",
            }
        ),
        encoding="utf-8",
    )

    app = create_app(data_dir=data_dir)
    with TestClient(app) as c:
        raw_text = c.get("/api/settings").text
        assert "super-secret-waha-key" not in raw_text
        assert "env-gemini-secret" not in raw_text

        data = c.get("/api/settings").json()
        w = data["config"]["waha"]
        assert w["enabled"] is True
        assert w["group_name"] == "Magazin"
        assert w["session"] == "family"
        assert w["sender_names"] == ["אבא"]
        assert w["poll_interval_seconds"] == 7.0
        assert w["api_key_status"] == {"configured_in_file": True, "configured_in_env": False}
        assert data["config"]["gemini"]["free_api_key_status"] == {
            "configured_in_file": False,
            "configured_in_env": True,
        }


def test_save_config_persists_preserves_and_clears_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_waha_gemini_env(monkeypatch)
    data_dir = tmp_path / "data"
    app = create_app(data_dir=data_dir)
    with TestClient(app) as c:
        with c.websocket_connect("/ws") as ws:
            r1 = c.put(
                "/api/settings/config",
                json={
                    "waha": {
                        "enabled": True,
                        "listener_enabled": True,
                        "base_url": "http://127.0.0.1:3005/",
                        "session": "home",
                        "group_name": "Groceries",
                        "sender_names": ["Alice", "alice", " Bob "],
                        "sender_ids": ["111@lid"],
                        "timeout": 20,
                        "poll_interval_seconds": 8,
                        "api_key": "initial-waha-key",
                    },
                    "gemini": {
                        "model": "gemini-2.5-flash",
                        "custom_rules": "bread = rye",
                        "free_api_key": "free-saved-key",
                    },
                },
            )
            assert r1.status_code == 200
            assert ws.receive_json() == {"type": "state_changed"}

        assert (data_dir / CONFIG_FILENAME).is_file()
        assert "initial-waha-key" not in r1.text
        assert "free-saved-key" not in r1.text
        body1 = r1.json()
        assert body1["config"]["waha"]["base_url"] == "http://127.0.0.1:3005"
        assert body1["config"]["waha"]["sender_names"] == ["Alice", "Bob"]
        assert body1["config"]["waha"]["api_key_status"]["configured_in_file"] is True
        assert body1["config"]["gemini"]["free_api_key_status"]["configured_in_file"] is True

        # Saving without secret fields preserves saved keys
        r2 = c.put(
            "/api/settings/config",
            json={
                "waha": {"group_name": "Groceries 2"},
                "gemini": {"custom_rules": "new rules"},
            },
        )
        assert r2.status_code == 200
        eff2 = load_effective_settings(data_dir)
        assert eff2["waha"]["api_key"] == "initial-waha-key"
        assert eff2["waha"]["group_name"] == "Groceries 2"
        assert eff2["gemini"]["free_api_key"] == "free-saved-key"
        assert eff2["gemini"]["custom_rules"] == "new rules"

        # Explicitly clearing removes the saved override
        r3 = c.put(
            "/api/settings/config",
            json={
                "waha": {"clear_api_key": True},
                "gemini": {"clear_free_api_key": True},
            },
        )
        assert r3.status_code == 200
        eff3 = load_effective_settings(data_dir)
        assert eff3["waha"]["api_key"] == ""
        assert eff3["gemini"]["free_api_key"] == ""

        # Validation rejects invalid URL and out-of-range poll interval
        assert c.put("/api/settings/config", json={"waha": {"base_url": "ftp://bad"}}).status_code == 400
        assert c.put("/api/settings/config", json={"waha": {"poll_interval_seconds": 0.5}}).status_code == 400


def test_languages_crud_and_validation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_waha_gemini_env(monkeypatch)
    data_dir = tmp_path / "data"
    app = create_app(data_dir=data_dir)
    with TestClient(app) as c:
        # Reject duplicate left/source language
        dup = c.put(
            "/api/settings/languages",
            json={
                "translations": [
                    {"source": "en", "target": "he"},
                    {"source": "en", "target": "fr"},
                ]
            },
        )
        assert dup.status_code == 400
        assert "Duplicate" in dup.json()["detail"]

        # Reject identical source & target
        same = c.put(
            "/api/settings/languages",
            json={"translations": [{"source": "en", "target": "en"}]},
        )
        assert same.status_code == 400

        # Reject unknown language code
        bad = c.put(
            "/api/settings/languages",
            json={"translations": [{"source": "xx", "target": "he"}]},
        )
        assert bad.status_code == 400

        # Save valid updated list
        with c.websocket_connect("/ws") as ws:
            ok = c.put(
                "/api/settings/languages",
                json={
                    "translations": [
                        {"source": "en", "target": "fr"},
                        {"source": "fr", "target": "he"},
                        {"source": "he", "target": "ru"},
                    ]
                },
            )
            assert ok.status_code == 200
            assert ws.receive_json() == {"type": "state_changed"}

        assert ok.json()["translations"] == [
            {"source": "en", "target": "fr"},
            {"source": "fr", "target": "he"},
            {"source": "he", "target": "ru"},
        ]
        assert c.get("/api/state").json()["translations"] == ok.json()["translations"]


def test_dynamic_translation_rules_and_multi_latin_detection() -> None:
    seen: list[tuple[str | None, str | None, str | None]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        sl = req.url.params.get("sl")
        tl = req.url.params.get("tl")
        q = req.url.params.get("q")
        seen.append((sl, tl, q))
        if sl == "auto":
            # Pretend "lait" is detected as French, "milk" as English
            detected = "fr" if q == "lait" else "en"
            return httpx.Response(200, json=[["milk", detected]])
        if tl == "he":
            return httpx.Response(200, json=[["חלב"]])
        return httpx.Response(200, json=[["lait"]])

    transport = httpx.MockTransport(handler)
    rules = [
        {"source": "en", "target": "fr"},
        {"source": "fr", "target": "he"},
    ]

    async def _run() -> None:
        fr_res = await translate_item_name("lait", rules=rules, transport=transport)
        assert fr_res["source_lang"] == "fr"
        assert fr_res["target_lang"] == "he"
        assert fr_res["source_short"] == "Fr"
        assert fr_res["target_short"] == "He"
        assert fr_res["translated"] == "חלב"

        en_res = await translate_item_name("milk", rules=rules, transport=transport)
        assert en_res["source_lang"] == "en"
        assert en_res["target_lang"] == "fr"
        assert en_res["translated"] == "lait"

        with pytest.raises(ValueError, match="No translation rule configured"):
            await translate_item_name("חלב", rules=rules, transport=transport)

    asyncio.run(_run())
    assert ("auto", "en", "lait") in seen
    assert ("fr", "he", "lait") in seen
    assert ("en", "fr", "milk") in seen


def test_multi_contact_waha_listener_and_live_reload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_waha_gemini_env(monkeypatch)

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/default/groups":
            return httpx.Response(200, json=[{"id": "G1@g.us", "subject": "Family"}])
        if req.url.path == "/api/default/groups/G1@g.us":
            return httpx.Response(
                200,
                json={
                    "id": "G1@g.us",
                    "participants": [
                        {"id": "dad@lid", "phoneNumber": "111@s.whatsapp.net"},
                        {"id": "mom@lid", "phoneNumber": "222@s.whatsapp.net"},
                        {"id": "other@lid", "phoneNumber": "333@s.whatsapp.net"},
                    ],
                },
            )
        if req.url.path == "/api/contacts":
            cid = req.url.params.get("contactId")
            if cid == "111@c.us":
                return httpx.Response(200, json={"name": "אבא", "lid": "dad@lid"})
            if cid == "222@c.us":
                return httpx.Response(200, json={"pushname": "אמא", "lid": "mom@lid"})
            return httpx.Response(200, json={"name": "Friend", "lid": "other@lid"})
        return httpx.Response(404)

    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    (data_dir / CONFIG_FILENAME).write_text(
        json.dumps(
            {
                "waha": {
                    "enabled": True,
                    "listener_enabled": True,
                    "base_url": "http://127.0.0.1:3000",
                    "session": "default",
                    "group_name": "Family",
                    "sender_names": ["אבא", "אמא"],
                    "poll_interval_seconds": 2,
                }
            }
        ),
        encoding="utf-8",
    )

    cfg = load_waha_listener_config(data_dir)
    assert cfg is not None
    assert cfg.sender_names == ("אבא", "אמא")
    res = asyncio.run(resolve_group_and_sender(cfg, transport=httpx.MockTransport(handler)))
    assert res is not None
    gid, matched = res
    assert gid == "G1@g.us"
    assert "dad@lid" in matched
    assert "mom@lid" in matched
    assert "111@c.us" in matched
    assert "222@c.us" in matched
    assert "other@lid" not in matched

    # Live reload stops/re-resolves when config.json changes
    logs: list[str] = []
    stop_event = asyncio.Event()

    async def _run_reload() -> None:
        task = asyncio.create_task(
            run_waha_message_listener(
                data_dir=data_dir,
                api_base_url="http://127.0.0.1:8765",
                get_catalog_names=list,
                stop_event=stop_event,
                log=logs.append,
                waha_transport=httpx.MockTransport(handler),
            )
        )
        await asyncio.sleep(0.15)
        # Disable listener live
        (data_dir / CONFIG_FILENAME).write_text(
            json.dumps(
                {
                    "waha": {
                        "enabled": True,
                        "listener_enabled": False,
                        "base_url": "http://127.0.0.1:3000",
                        "session": "default",
                        "group_name": "Family",
                        "sender_names": ["אבא"],
                        "poll_interval_seconds": 2,
                    }
                }
            ),
            encoding="utf-8",
        )
        # Cancel wait promptly
        stop_event.set()
        await asyncio.wait_for(task, timeout=3.0)

    asyncio.run(_run_reload())


def test_settings_restricted_to_local_requests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_waha_gemini_env(monkeypatch)
    app = create_app(data_dir=tmp_path / "data", access_token="tokSecret")

    # Direct localhost (no proxy headers) -> is_local=True and settings allowed
    with TestClient(app, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50000)) as local_c:
        state_local = local_c.get("/api/state", headers={"Host": "127.0.0.1:8765"})
        assert state_local.status_code == 200
        assert state_local.json()["is_local"] is True
        assert local_c.get("/api/settings", headers={"Host": "127.0.0.1:8765"}).status_code == 200

    # Proxied / Cloudflare request (even with valid token cookie) -> is_local=False and 403 on settings
    ext_headers = {
        "CF-Connecting-IP": "1.2.3.4",
        "X-Forwarded-Proto": "https",
        "Cookie": "shopping_access=tokSecret",
    }
    with TestClient(app, base_url="https://demo.trycloudflare.com") as ext_c:
        state_ext = ext_c.get("/api/state", headers=ext_headers)
        assert state_ext.status_code == 200
        assert state_ext.json()["is_local"] is False
        assert ext_c.get("/api/settings", headers=ext_headers).status_code == 403
        assert ext_c.put("/api/settings/config", headers=ext_headers, json={}).status_code == 403
        assert (
            ext_c.put("/api/settings/languages", headers=ext_headers, json={"translations": []}).status_code
            == 403
        )

