"""Unit tests for WAHA group helpers (webapp/vendor/whatsapp_notifier.py) and webapp/waha_sync.py."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx

from webapp.vendor.whatsapp_notifier import (
    NotificationConfig,
    find_waha_group_id,
    list_waha_groups,
    update_waha_group_description,
)
from webapp.waha_sync import load_waha_sync_config, sync_url_to_waha_group


def _make_config() -> NotificationConfig:
    return NotificationConfig(
        provider="waha",
        base_url="http://127.0.0.1:3000",
        api_key="test-key",
        session="default",
    )


def test_list_and_find_waha_groups_across_engine_formats() -> None:
    payloads = [
        # WEBJS list with string id + subject
        [{"id": "111@g.us", "subject": "Family"}, {"id": "222@g.us", "subject": "Family Shopping"}],
        # WEBJS list with nested id._serialized
        [{"id": {"_serialized": "333@g.us"}, "name": "family shopping"}],
        # NOWEB dict keyed by JID
        {"444@g.us": {"subject": "FAMILY SHOPPING"}, "555@g.us": {"subject": "Other"}},
        # GOWS list with JID + Name
        [{"JID": "666@g.us", "Name": "Family Shopping"}],
    ]
    expected_ids = ["222@g.us", "333@g.us", "444@g.us", "666@g.us"]

    async def _run() -> None:
        cfg = _make_config()
        for payload, expected_id in zip(payloads, expected_ids):
            transport = httpx.MockTransport(lambda req, p=payload: httpx.Response(200, json=p))
            ok, groups = await list_waha_groups(cfg, transport=transport)
            assert ok is True
            assert isinstance(groups, list)
            ok2, gid = await find_waha_group_id(cfg, "Family Shopping", transport=transport)
            assert ok2 is True
            assert gid == expected_id

    asyncio.run(_run())


def test_update_waha_group_description_sends_put_with_encoded_id_and_key() -> None:
    recorded: list[tuple[str, str, str, dict]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8")) if req.content else {}
        recorded.append((req.method, str(req.url), req.headers.get("x-api-key", ""), body))
        if req.method == "GET":
            return httpx.Response(200, json=[{"id": "12345@g.us", "subject": "Family Shopping"}])
        if req.method == "PUT":
            return httpx.Response(200, json=True)
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    cfg = _make_config()

    ok, msg = asyncio.run(
        update_waha_group_description(
            cfg,
            group_name="Family Shopping",
            description="https://abc-123.trycloudflare.com",
            transport=transport,
        )
    )
    assert ok is True
    assert "Family Shopping" in msg
    assert recorded[0][0] == "GET"
    assert recorded[0][1] == "http://127.0.0.1:3000/api/default/groups"
    assert recorded[0][2] == "test-key"
    assert recorded[1][0] == "PUT"
    assert recorded[1][1] == "http://127.0.0.1:3000/api/default/groups/12345%40g.us/description"
    assert recorded[1][2] == "test-key"
    assert recorded[1][3] == {"description": "https://abc-123.trycloudflare.com"}


def test_sync_url_to_waha_group_dedup_change_and_retry(tmp_path: Path) -> None:
    # No config file -> disabled cleanly
    assert load_waha_sync_config(tmp_path) is None
    assert asyncio.run(sync_url_to_waha_group("https://x.trycloudflare.com", data_dir=tmp_path)) is False

    # Write config
    (tmp_path / "waha.json").write_text(
        json.dumps(
            {
                "enabled": True,
                "base_url": "http://127.0.0.1:3000",
                "api_key": "secret",
                "session": "default",
                "group_name": "Family Shopping",
            }
        ),
        encoding="utf-8",
    )

    # Disabled flag skips
    assert load_waha_sync_config(tmp_path, disabled=True) is None

    put_calls: list[str] = []
    fail_once = {"flag": True}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "GET":
            if fail_once["flag"]:
                fail_once["flag"] = False
                raise httpx.ConnectError("WAHA booting")
            return httpx.Response(200, json=[{"id": "999@g.us", "subject": "Family Shopping"}])
        if req.method == "PUT":
            body = json.loads(req.content.decode("utf-8"))
            put_calls.append(body["description"])
            return httpx.Response(200, json=True)
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    logs: list[str] = []

    async def _run() -> None:
        # 1. Fails once then retries and succeeds
        ok1 = await sync_url_to_waha_group(
            "https://first.trycloudflare.com",
            data_dir=tmp_path,
            retry_delays=(0.01,),
            log=logs.append,
            transport=transport,
        )
        assert ok1 is True
        assert put_calls == ["https://first.trycloudflare.com"]
        assert any("retrying" in line for line in logs)

        # 2. Same URL -> skipped (no second PUT)
        ok2 = await sync_url_to_waha_group(
            "https://first.trycloudflare.com",
            data_dir=tmp_path,
            retry_delays=(0.01,),
            log=logs.append,
            transport=transport,
        )
        assert ok2 is True
        assert put_calls == ["https://first.trycloudflare.com"]

        # 3. New URL after restart -> PUTs updated URL
        ok3 = await sync_url_to_waha_group(
            "https://second.trycloudflare.com",
            data_dir=tmp_path,
            retry_delays=(0.01,),
            log=logs.append,
            transport=transport,
        )
        assert ok3 is True
        assert put_calls == ["https://first.trycloudflare.com", "https://second.trycloudflare.com"]

    asyncio.run(_run())
