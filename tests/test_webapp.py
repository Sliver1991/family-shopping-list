"""Automated tests for the Family Shopping List FastAPI web app and SQLite store."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from webapp.parser import ParsedWebItem, collapse_parsed_items, parse_web_items_text
from webapp.server import create_app
from webapp.translator import pick_translation_pair, translate_item_name


def _make_png_bytes(width: int = 120, height: int = 80, color: tuple[int, int, int] = (40, 120, 220)) -> bytes:
    buf = BytesIO()
    img = Image.new("RGB", (width, height), color)
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_jpeg_with_exif_orientation(width: int = 2400, height: int = 1200) -> bytes:
    buf = BytesIO()
    img = Image.new("RGB", (width, height), (200, 90, 60))
    exif = Image.Exif()
    # Orientation 6 = rotate 90 deg CW on display (so transposed becomes 1200x2400 -> scaled to 800x1600)
    exif[0x0112] = 6
    img.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    app = create_app(data_dir=tmp_path / "data")
    with TestClient(app) as c:
        yield c


# ---------------------------------------------------------------------------
# 1. Shopping list CRUD & shared catalog sync
# ---------------------------------------------------------------------------

def test_shopping_list_crud_and_catalog_persistence(client: TestClient) -> None:
    # Add item -> blank quantity by default, auto-added to Tab 2 catalog
    r = client.post("/api/shopping-list", json={"name": "Milk"})
    assert r.status_code == 200
    body = r.json()
    assert body["added"] is True
    milk_id = body["item"]["id"]
    assert body["item"]["quantity"] == ""
    assert body["item"]["in_shopping_list"] is True

    # Case-insensitive dedup
    r_dup = client.post("/api/shopping-list", json={"name": "milk"})
    assert r_dup.status_code == 200
    assert r_dup.json()["added"] is False
    assert r_dup.json()["item"]["id"] == milk_id

    # Update free-text quantity ("2", "500g", "")
    for qty in ("2", "500g", "2 packs", ""):
        u = client.patch(f"/api/shopping-list/{milk_id}", json={"quantity": qty})
        assert u.status_code == 200
        assert u.json()["quantity"] == qty

    # Unicode items & alphabetical sorting
    client.post("/api/shopping-list", json={"name": "Apples"})
    client.post("/api/shopping-list", json={"name": "חלב"})
    client.post("/api/shopping-list", json={"name": "хлеб"})
    listing = client.get("/api/shopping-list").json()
    names = [x["name"] for x in listing]
    assert names == sorted(names, key=str.casefold)

    # Remove single item from shopping list -> stays in catalog
    d = client.delete(f"/api/shopping-list/{milk_id}")
    assert d.status_code == 200
    assert all(x["id"] != milk_id for x in client.get("/api/shopping-list").json())
    catalog_ids = [x["id"] for x in client.get("/api/items").json()]
    assert milk_id in catalog_ids

    # Clear entire shopping list -> catalog remains intact
    clr = client.post("/api/shopping-list/clear")
    assert clr.status_code == 200
    assert clr.json()["cleared"] == 3
    assert client.get("/api/shopping-list").json() == []
    assert len(client.get("/api/items").json()) == 4


# ---------------------------------------------------------------------------
# 2. Shared item details, tags & orphan pruning
# ---------------------------------------------------------------------------

def test_shared_item_details_tags_and_permanent_delete(client: TestClient) -> None:
    milk = client.post("/api/shopping-list", json={"name": "Milk"}).json()["item"]
    bread = client.post("/api/items", json={"name": "Bread"}).json()["item"]
    assert bread["in_shopping_list"] is False

    # Update name, notes, and tags (including case-insensitive dedup)
    upd = client.patch(
        f"/api/items/{milk['id']}",
        json={
            "name": "Whole Milk",
            "notes": "3% Tnuva\nTop shelf",
            "tags": ["Dairy", "dairy", "Supermarket", "חלביה", "  "],
        },
    )
    assert upd.status_code == 200
    item_data = upd.json()
    assert item_data["name"] == "Whole Milk"
    assert item_data["notes"] == "3% Tnuva\nTop shelf"
    assert len(item_data["tags"]) == 3

    # Shared across Tab 1 & Tab 2
    list_item = client.get("/api/shopping-list").json()[0]
    cat_item = [x for x in client.get("/api/items").json() if x["id"] == milk["id"]][0]
    assert list_item["name"] == cat_item["name"] == "Whole Milk"
    assert list_item["tags"] == cat_item["tags"]
    assert list_item["notes"] == cat_item["notes"]

    # Renaming to an existing item name returns 409
    conflict = client.patch(f"/api/items/{milk['id']}", json={"name": "bread"})
    assert conflict.status_code == 409

    # Add shared tag to Bread reusing canonical casing ("Dairy")
    client.patch(f"/api/items/{bread['id']}", json={"tags": ["dairy"]})
    tags_before = {t["name"]: t["count"] for t in client.get("/api/tags").json()}
    assert tags_before["Dairy"] == 2
    assert tags_before["Supermarket"] == 1

    # Remove unique tags from Milk -> orphan tags pruned automatically
    client.patch(f"/api/items/{milk['id']}", json={"tags": ["Dairy"]})
    tags_after = {t["name"]: t["count"] for t in client.get("/api/tags").json()}
    assert tags_after == {"Dairy": 2}

    # Permanent delete removes from both catalog and shopping list
    img_resp = client.post(
        f"/api/items/{milk['id']}/images",
        files=[("files", ("a.png", _make_png_bytes(), "image/png"))],
    )
    assert img_resp.status_code == 200
    saved_filename = img_resp.json()["images"][0]["filename"]
    uploads_dir: Path = client.app.state.uploads_dir
    assert (uploads_dir / saved_filename).is_file()

    assert client.delete(f"/api/items/{milk['id']}").status_code == 200
    assert client.get(f"/api/items/{milk['id']}").status_code == 404
    assert client.get("/api/shopping-list").json() == []
    assert not (uploads_dir / saved_filename).exists()


# ---------------------------------------------------------------------------
# 3. Multi-image upload, EXIF/resize & validation
# ---------------------------------------------------------------------------

def test_multi_image_upload_resize_serve_and_delete(client: TestClient) -> None:
    item = client.post("/api/shopping-list", json={"name": "Cheese"}).json()["item"]
    uploads_dir: Path = client.app.state.uploads_dir

    resp = client.post(
        f"/api/items/{item['id']}/images",
        files=[
            ("files", ("small.png", _make_png_bytes(160, 100), "image/png")),
            ("files", ("large.jpg", _make_jpeg_with_exif_orientation(2400, 1200), "image/jpeg")),
        ],
    )
    assert resp.status_code == 200
    images = resp.json()["images"]
    assert len(images) == 2

    # First image served as WebP
    served = client.get(images[0]["url"])
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/webp"

    # Second image EXIF transposed (portrait) and downscaled to <=1600px
    assert images[1]["height"] == 1600
    assert images[1]["width"] == 800

    # Reject non-image bytes without leaving orphan files
    before_files = set(p.name for p in uploads_dir.iterdir())
    bad = client.post(
        f"/api/items/{item['id']}/images",
        files=[("files", ("bad.txt", b"not an image", "text/plain"))],
    )
    assert bad.status_code == 400
    assert set(p.name for p in uploads_dir.iterdir()) == before_files

    # Reject path traversal filename
    assert client.get("/api/uploads/..%2Fshopping.db").status_code == 404
    assert client.get("/api/uploads/not-valid-name.webp").status_code == 404

    # Delete single image removes from DB and disk
    del_resp = client.delete(f"/api/images/{images[0]['id']}")
    assert del_resp.status_code == 200
    assert not (uploads_dir / images[0]["filename"]).exists()
    assert (uploads_dir / images[1]["filename"]).exists()
    refreshed = client.get(f"/api/items/{item['id']}").json()
    assert len(refreshed["images"]) == 1


# ---------------------------------------------------------------------------
# 4. Tab 3 Bulk parser & duplicate handling
# ---------------------------------------------------------------------------

def test_bulk_parser_multilingual_and_collapse() -> None:
    raw = "milk, bread x2\nחלב x2\n2х пастрома\n2% milk\n7up\neggs, eggs"
    parsed = parse_web_items_text(raw)
    assert parsed == [
        ParsedWebItem("milk", None),
        ParsedWebItem("bread", 2),
        ParsedWebItem("חלב", 2),
        ParsedWebItem("пастрома", 2),
        ParsedWebItem("2% milk", None),
        ParsedWebItem("7up", None),
        ParsedWebItem("eggs", None),
        ParsedWebItem("eggs", None),
    ]
    collapsed = collapse_parsed_items(parsed)
    assert ParsedWebItem("milk", None) in collapsed
    assert ParsedWebItem("eggs", 2) in collapsed


def test_bulk_add_skip_and_increment_modes(client: TestClient) -> None:
    # Preview endpoint
    preview = client.post("/api/bulk/preview", json={"text": "milk, bread x2\nחלב x2\n2х пастрома"})
    assert preview.status_code == 200
    assert preview.json()["items"] == [
        {"name": "milk", "explicit_qty": None},
        {"name": "bread", "explicit_qty": 2},
        {"name": "חלב", "explicit_qty": 2},
        {"name": "пастрома", "explicit_qty": 2},
    ]

    # Add initially: milk stays blank, bread gets "2"
    add1 = client.post("/api/bulk/add", json={"text": "milk, bread x2, 2х пастрома, rice"})
    assert add1.status_code == 200
    assert add1.json()["summary"] == {"added": 4, "updated": 0, "skipped": 0}

    by_name = {x["name"]: x for x in client.get("/api/shopping-list").json()}
    assert by_name["milk"]["quantity"] == ""
    assert by_name["bread"]["quantity"] == "2"
    assert by_name["пастрома"]["quantity"] == "2"
    assert by_name["rice"]["quantity"] == ""

    # All bulk-added items also exist in Tab 2 catalog
    cat_names = {x["name"] for x in client.get("/api/items").json()}
    assert {"milk", "bread", "пастрома", "rice"}.issubset(cat_names)

    # Set non-numeric free-text quantity on rice
    client.patch(f"/api/shopping-list/{by_name['rice']['id']}", json={"quantity": "500g"})

    # Duplicate mode = skip leaves existing unchanged
    skip_res = client.post(
        "/api/bulk/add",
        json={"text": "milk, bread x3, pasta", "on_duplicate": "skip"},
    )
    assert skip_res.status_code == 200
    assert skip_res.json()["summary"] == {"added": 1, "updated": 0, "skipped": 2}
    by_name = {x["name"]: x for x in client.get("/api/shopping-list").json()}
    assert by_name["milk"]["quantity"] == ""
    assert by_name["bread"]["quantity"] == "2"

    # Duplicate mode = increment: blank counts as 1 -> 1+1=2; "2"+3="5"; "500g"+2="500g + 2"
    inc_res = client.post(
        "/api/bulk/add",
        json={"text": "milk, bread x3, rice x2", "on_duplicate": "increment"},
    )
    assert inc_res.status_code == 200
    assert inc_res.json()["summary"] == {"added": 0, "updated": 3, "skipped": 0}
    by_name = {x["name"]: x for x in client.get("/api/shopping-list").json()}
    assert by_name["milk"]["quantity"] == "2"
    assert by_name["bread"]["quantity"] == "5"
    assert by_name["rice"]["quantity"] == "500g + 2"


# ---------------------------------------------------------------------------
# 5. WebSocket live sync broadcast
# ---------------------------------------------------------------------------

def test_websocket_broadcast_on_mutation(client: TestClient) -> None:
    with client.websocket_connect("/ws") as ws:
        r = client.post("/api/shopping-list", json={"name": "Eggs"})
        assert r.status_code == 200
        msg = ws.receive_json()
        assert msg == {"type": "state_changed"}


# ---------------------------------------------------------------------------
# 6. Static assets served
# ---------------------------------------------------------------------------

def test_static_frontend_routes(client: TestClient) -> None:
    assert client.get("/").status_code == 200
    assert client.get("/manifest.json").status_code == 200
    assert client.get("/static/styles.css").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/api/health").json() == {"status": "ok"}


# ---------------------------------------------------------------------------
# 7. Item name translation (RU↔HE, EN→HE)
# ---------------------------------------------------------------------------

def test_translate_language_direction_rules() -> None:
    assert pick_translation_pair("хлеб") == ("ru", "he")
    assert pick_translation_pair("חלב") == ("he", "ru")
    assert pick_translation_pair("Milk") == ("en", "he")


def test_translate_item_name_with_mock_transport() -> None:
    import asyncio

    seen_params: list[tuple[str | None, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_params.append((request.url.params.get("sl"), request.url.params.get("tl")))
        tl = request.url.params.get("tl")
        return httpx.Response(200, json=[["לחם" if tl == "he" else "молоко"]])

    transport = httpx.MockTransport(handler)

    async def _run() -> None:
        ru_res = await translate_item_name("хлеб", transport=transport)
        assert ru_res == {
            "original": "хлеб",
            "translated": "לחם",
            "source_lang": "ru",
            "target_lang": "he",
            "source_short": "Ru",
            "target_short": "He",
        }

        he_res = await translate_item_name("חלב", transport=transport)
        assert he_res == {
            "original": "חלב",
            "translated": "молоко",
            "source_lang": "he",
            "target_lang": "ru",
            "source_short": "He",
            "target_short": "Ru",
        }

        en_res = await translate_item_name("Bread", transport=transport)
        assert en_res == {
            "original": "Bread",
            "translated": "לחם",
            "source_lang": "en",
            "target_lang": "he",
            "source_short": "Eng",
            "target_short": "He",
        }

    asyncio.run(_run())
    assert seen_params == [("ru", "he"), ("he", "ru"), ("en", "he")]


def test_translate_api_endpoint_mocked(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_translate(text: str, **_kwargs) -> dict[str, str]:
        cleaned = text.strip()
        if not cleaned:
            raise ValueError("Text cannot be empty.")
        src, dst = pick_translation_pair(cleaned)
        mapping = {"хлеб": "לחם", "חלב": "молоко", "Milk": "חלב"}
        return {
            "original": cleaned,
            "translated": mapping.get(cleaned, cleaned),
            "source_lang": src,
            "target_lang": dst,
        }

    monkeypatch.setattr("webapp.server.translate_item_name", fake_translate)

    r_ru = client.post("/api/translate", json={"text": "хлеб"})
    assert r_ru.status_code == 200
    assert r_ru.json() == {"original": "хлеб", "translated": "לחם", "source_lang": "ru", "target_lang": "he"}

    r_he = client.post("/api/translate", json={"text": "חלב"})
    assert r_he.status_code == 200
    assert r_he.json() == {"original": "חלב", "translated": "молоко", "source_lang": "he", "target_lang": "ru"}

    r_en = client.post("/api/translate", json={"text": "Milk"})
    assert r_en.status_code == 200
    assert r_en.json() == {"original": "Milk", "translated": "חלב", "source_lang": "en", "target_lang": "he"}

    r_empty = client.post("/api/translate", json={"text": "   "})
    assert r_empty.status_code == 400


def test_proactor_disconnect_filter_suppresses_only_winerror_10054() -> None:
    import sys
    from unittest.mock import MagicMock

    import run_webapp

    if sys.platform != "win32":
        return

    fake_loop = MagicMock()
    captured = {}

    def _set(fn):
        captured["handler"] = fn

    fake_loop.set_exception_handler.side_effect = _set
    run_webapp._install_proactor_disconnect_filter(fake_loop)
    handler = captured["handler"]

    reset_exc = ConnectionResetError("connection lost")
    reset_exc.winerror = 10054  # type: ignore[attr-defined]
    handler(
        fake_loop,
        {
            "exception": reset_exc,
            "message": "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)",
        },
    )
    fake_loop.default_exception_handler.assert_not_called()

    real_exc = RuntimeError("boom")
    real_ctx = {"exception": real_exc, "message": "Real failure"}
    handler(fake_loop, real_ctx)
    fake_loop.default_exception_handler.assert_called_once_with(real_ctx)


# ---------------------------------------------------------------------------
# 8. Secret URL access token gate
# ---------------------------------------------------------------------------

def test_access_token_blocks_external_and_allows_tokenized_entry(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path / "data", access_token="s3cr3tToken")
    ext_headers = {
        "CF-Connecting-IP": "1.2.3.4",
        "X-Forwarded-Proto": "https",
    }

    with TestClient(app, base_url="https://demo.trycloudflare.com") as c:
        # External bots without token get 404 everywhere
        for path in ("/", "/api/state", "/static/app.js", "/api/docs", "/openapi.json", "/k/wrong"):
            resp = c.get(path, headers=dict(ext_headers), follow_redirects=False)
            assert resp.status_code == 404, f"Expected 404 for {path}, got {resp.status_code}"

        # WebSocket rejected without cookie
        with pytest.raises(Exception):
            with c.websocket_connect("/ws", headers=dict(ext_headers)) as ws:
                ws.receive_text()

        # Visiting valid /k/<token> redirects to / and sets HttpOnly Secure cookie
        enter = c.get("/k/s3cr3tToken", headers=dict(ext_headers), follow_redirects=False)
        assert enter.status_code == 302
        assert enter.headers["location"] == "/"
        assert "shopping_access=s3cr3tToken" in enter.headers.get("set-cookie", "")
        assert "HttpOnly" in enter.headers.get("set-cookie", "")
        assert "Secure" in enter.headers.get("set-cookie", "")

        # Subsequent requests with cookie succeed
        assert c.get("/", headers=dict(ext_headers)).status_code == 200
        assert c.get("/api/state", headers=dict(ext_headers)).status_code == 200
        assert c.get("/static/app.js", headers=dict(ext_headers)).status_code == 200
        # Pass Cookie explicitly since Starlette's TestClient upgrades WebSockets over ws://
        with c.websocket_connect(
            "/ws",
            headers={**ext_headers, "Cookie": "shopping_access=s3cr3tToken"},
        ) as ws:
            c.post("/api/shopping-list", headers=dict(ext_headers), json={"name": "Tea"})
            assert ws.receive_json() == {"type": "state_changed"}

    # Direct unproxied localhost request works without token
    with TestClient(app, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50000)) as local_c:
        assert local_c.get("/", headers={"Host": "127.0.0.1:8765"}).status_code == 200
        assert local_c.get("/api/state", headers={"Host": "127.0.0.1:8765"}).status_code == 200


# ---------------------------------------------------------------------------
# 9. Master catalog change log (All Items history)
# ---------------------------------------------------------------------------

def test_catalog_change_logs_tracking(client: TestClient) -> None:
    # 1. Individual add via Tab 1 & Tab 2
    milk = client.post("/api/shopping-list", json={"name": "Milk"}).json()["item"]
    bread = client.post("/api/items", json={"name": "Bread"}).json()["item"]

    # Shopping-list-only operations must NOT create catalog logs
    client.post("/api/shopping-list", json={"name": "milk"})
    client.patch(f"/api/shopping-list/{milk['id']}", json={"quantity": "2"})
    client.delete(f"/api/shopping-list/{milk['id']}")
    client.post("/api/shopping-list/clear")

    # 2. Bulk add: 1 new item (Eggs) + 1 existing item (Bread) -> logs only Eggs as bulk
    client.post("/api/bulk/add", json={"text": "Bread, Eggs"})

    # 3. Modify Milk: rename, notes, tags + no-op PATCH (should log nothing)
    client.patch(f"/api/items/{milk['id']}", json={"name": "Whole Milk", "notes": "3% fat", "tags": ["Dairy"]})
    client.patch(f"/api/items/{milk['id']}", json={"name": "Whole Milk", "notes": "3% fat", "tags": ["dairy"]})
    client.patch(f"/api/items/{milk['id']}", json={"tags": ["Dairy", "Supermarket"]})

    # 4. Upload 2 photos at once (single batch log entry) + delete 1 photo
    img_resp = client.post(
        f"/api/items/{milk['id']}/images",
        files=[
            ("files", ("front.png", _make_png_bytes(100, 100), "image/png")),
            ("files", ("back.png", _make_png_bytes(100, 100), "image/png")),
        ],
    )
    assert img_resp.status_code == 200
    first_img_id = img_resp.json()["images"][0]["id"]
    client.delete(f"/api/images/{first_img_id}")

    # 5. Permanent delete preserves history and logs deletion
    client.delete(f"/api/items/{milk['id']}")

    logs = client.get("/api/logs").json()
    state_logs = client.get("/api/state").json()["logs"]
    assert logs == state_logs

    # Newest-first order
    actions = [(e["action"], e["item_name"], e["details"]) for e in logs]
    assert actions[0] == ("deleted", "Whole Milk", {})
    assert actions[1] == ("photo_removed", "Whole Milk", {"original_name": "front.png"})
    assert actions[2] == ("photo_added", "Whole Milk", {"count": 2, "names": ["front.png", "back.png"]})
    assert actions[3] == ("tags_updated", "Whole Milk", {"added": ["Supermarket"], "removed": []})
    # Rename, notes, and initial tag update share the same PATCH on Whole Milk
    patch_entries = [(a, d) for a, n, d in actions[4:7] if n == "Whole Milk"]
    assert ("renamed", {"old": "Milk", "new": "Whole Milk"}) in patch_entries
    assert ("notes_updated", {"old": "", "new": "3% fat"}) in patch_entries
    assert ("tags_updated", {"added": ["Dairy"], "removed": []}) in patch_entries
    assert actions[7] == ("added", "Eggs", {"source": "bulk"})
    assert actions[8] == ("added", "Bread", {"source": "individual"})
    assert actions[9] == ("added", "Milk", {"source": "individual"})
    assert len(logs) == 10


def test_wait_for_trycloudflare_dns_polls_until_answer() -> None:
    import asyncio

    import run_webapp

    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        assert req.url.params.get("name") == "demo-test.trycloudflare.com"
        if calls["n"] == 1:
            return httpx.Response(200, json={"Status": 3})
        return httpx.Response(200, json={"Status": 0, "Answer": [{"data": "104.18.0.1"}]})

    transport = httpx.MockTransport(handler)
    ok = asyncio.run(
        run_webapp._wait_for_trycloudflare_dns(
            "https://demo-test.trycloudflare.com",
            poll_interval=0.01,
            extra_settle=0.01,
            transport=transport,
        )
    )
    assert ok is True
    assert calls["n"] == 2

    # Non-trycloudflare hosts return immediately without querying DoH
    ok_custom = asyncio.run(
        run_webapp._wait_for_trycloudflare_dns(
            "https://list.example.com",
            transport=transport,
        )
    )
    assert ok_custom is True
    assert calls["n"] == 2


# ---------------------------------------------------------------------------
# 10. Catalog export & import (ZIP backup + plain JSON merge)
# ---------------------------------------------------------------------------

def test_catalog_export_and_import_zip_roundtrip_idempotent(tmp_path: Path) -> None:
    import json
    import zipfile

    src_app = create_app(data_dir=tmp_path / "src")
    with TestClient(src_app) as src:
        milk = src.post("/api/items", json={"name": "חלב"}).json()["item"]
        src.patch(f"/api/items/{milk['id']}", json={"notes": "3% Tnuva", "tags": ["חלבי", "Supermarket"]})
        img_resp = src.post(
            f"/api/items/{milk['id']}/images",
            files=[("files", ("carton.png", _make_png_bytes(160, 120), "image/png"))],
        )
        assert img_resp.status_code == 200
        bread = src.post("/api/items", json={"name": "хлеб"}).json()["item"]
        src.patch(f"/api/items/{bread['id']}", json={"tags": ["Bakery"]})

        exp = src.get("/api/items/export")
        assert exp.status_code == 200
        assert exp.headers["content-type"] == "application/zip"
        zip_bytes = exp.content

        # Verify archive layout
        with zipfile.ZipFile(BytesIO(zip_bytes), "r") as zf:
            names = set(zf.namelist())
            assert "items.json" in names
            assert any(n.startswith("images/") and n.endswith(".webp") for n in names)
            manifest = json.loads(zf.read("items.json").decode("utf-8"))
            assert len(manifest["items"]) == 2

    # Import into a fresh database
    dst_app = create_app(data_dir=tmp_path / "dst")
    with TestClient(dst_app) as dst:
        imp1 = dst.post(
            "/api/items/import",
            files={"file": ("backup.zip", zip_bytes, "application/zip")},
        )
        assert imp1.status_code == 200
        assert imp1.json()["summary"] == {
            "added": 2,
            "updated": 0,
            "unchanged": 0,
            "images_added": 1,
        }
        # Catalog populated, active shopping list untouched
        assert dst.get("/api/shopping-list").json() == []
        by_name = {x["name"]: x for x in dst.get("/api/items").json()}
        assert by_name["חלב"]["notes"] == "3% Tnuva"
        assert set(by_name["חלב"]["tags"]) == {"חלבי", "Supermarket"}
        assert len(by_name["חלב"]["images"]) == 1
        assert dst.get(by_name["חלב"]["images"][0]["url"]).status_code == 200
        assert by_name["хлеб"]["tags"] == ["Bakery"]

        # Log records source="import"
        logs = dst.get("/api/logs").json()
        assert any(e["action"] == "added" and e["details"] == {"source": "import"} for e in logs)

        # Re-importing the exact same ZIP is 100% idempotent (no duplicate notes, tags, or photos)
        imp2 = dst.post(
            "/api/items/import",
            files={"file": ("backup.zip", zip_bytes, "application/zip")},
        )
        assert imp2.status_code == 200
        assert imp2.json()["summary"] == {
            "added": 0,
            "updated": 0,
            "unchanged": 2,
            "images_added": 0,
        }
        by_name2 = {x["name"]: x for x in dst.get("/api/items").json()}
        assert len(by_name2["חלב"]["images"]) == 1
        assert by_name2["חלב"]["notes"] == "3% Tnuva"


def test_catalog_import_plain_json_merge_and_validation(client: TestClient) -> None:
    import json

    milk = client.post("/api/items", json={"name": "Milk"}).json()["item"]
    client.patch(f"/api/items/{milk['id']}", json={"notes": "Existing note", "tags": ["Dairy"]})

    # Plain JSON object merges non-destructively
    payload = json.dumps(
        {
            "items": [
                {"name": "milk", "notes": "New note", "tags": ["dairy", "Fridge"]},
                {"name": "Eggs", "description": "Free range", "tags": ["Protein"]},
            ]
        }
    ).encode("utf-8")
    r1 = client.post("/api/items/import", files={"file": ("items.json", payload, "application/json")})
    assert r1.status_code == 200
    assert r1.json()["summary"] == {"added": 1, "updated": 1, "unchanged": 0, "images_added": 0}

    by_name = {x["name"]: x for x in client.get("/api/items").json()}
    assert by_name["Milk"]["notes"] == "Existing note\nNew note"
    assert set(by_name["Milk"]["tags"]) == {"Dairy", "Fridge"}
    assert by_name["Eggs"]["notes"] == "Free range"
    assert by_name["Eggs"]["tags"] == ["Protein"]

    # Bare array JSON also works
    bare = json.dumps([{"name": "Tea", "tags": ["Drinks"]}]).encode("utf-8")
    r2 = client.post("/api/items/import", files={"file": ("list.json", bare, "application/json")})
    assert r2.status_code == 200
    assert r2.json()["summary"]["added"] == 1

    # Invalid JSON / empty / corrupt ZIP rejected with 400
    assert client.post("/api/items/import", files={"file": ("bad.json", b"{not json", "application/json")}).status_code == 400
    assert client.post("/api/items/import", files={"file": ("empty.json", b"", "application/json")}).status_code == 400
    assert client.post("/api/items/import", files={"file": ("bad.zip", b"not a zip", "application/zip")}).status_code == 400

    # JSON export format works too
    jexp = client.get("/api/items/export?format=json")
    assert jexp.status_code == 200
    assert len(jexp.json()["items"]) == 3


# ---------------------------------------------------------------------------
# 11. ASGI entrypoint environment configuration
# ---------------------------------------------------------------------------

def test_asgi_entrypoint_reads_env_vars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib
    import sys

    data_dir = tmp_path / "asgi_data"
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("ACCESS_TOKEN", "env-token-123")
    monkeypatch.delitem(sys.modules, "webapp.asgi", raising=False)
    loaded = importlib.import_module("webapp.asgi")
    assert loaded.app.state.access_token == "env-token-123"
    assert loaded.app.state.uploads_dir == data_dir / "uploads"
    assert (data_dir / "shopping.db").is_file()
