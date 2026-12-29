"""FastAPI application and WebSocket live-sync hub for the family shopping list."""

from __future__ import annotations

import hashlib
import json
import uuid
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from fastapi import FastAPI, File, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel


from webapp.vendor.fastapi_token_gate import (
    install_token_gate,
    is_direct_local_request,
    is_websocket_authorized,
)

from webapp.db import ItemConflictError, ShoppingStore
from webapp.images import (
    InvalidImageError,
    delete_upload_files,
    resolve_upload_path,
    save_uploaded_image,
)
from webapp.parser import collapse_parsed_items, parse_web_items_text
from webapp.settings import (
    get_public_settings,
    get_translation_rules,
    save_config_section,
    save_translation_rules,
)
from webapp.translator import translate_item_name

STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
ACCESS_COOKIE_NAME = "shopping_access"


class ConnectionManager:
    """Tracks connected WebSocket clients and broadcasts lightweight state change notices."""

    def __init__(self) -> None:
        self._clients: list[WebSocket] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.append(ws)

    def disconnect(self, ws: WebSocket) -> None:
        if ws in self._clients:
            self._clients.remove(ws)

    async def broadcast_state_changed(self) -> None:
        dead: list[WebSocket] = []
        payload = {"type": "state_changed"}
        for ws in list(self._clients):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


class ShoppingAddBody(BaseModel):
    name: str | None = None
    item_id: int | None = None
    quantity: str = ""


class ShoppingQuantityBody(BaseModel):
    quantity: str = ""


class CatalogCreateBody(BaseModel):
    name: str


class ItemUpdateBody(BaseModel):
    name: str | None = None
    notes: str | None = None
    tags: list[str] | None = None


class BulkPreviewBody(BaseModel):
    text: str = ""


class BulkAddBody(BaseModel):
    text: str = ""
    on_duplicate: Literal["skip", "increment"] = "skip"


class StructuredImportItem(BaseModel):
    name: str
    quantity: str = ""
    description: str = ""


class StructuredImportBody(BaseModel):
    items: list[StructuredImportItem] = []
    source: str = "json"


class TranslateBody(BaseModel):
    text: str = ""


class WahaConfigUpdateBody(BaseModel):
    enabled: bool | None = None
    listener_enabled: bool | None = None
    base_url: str | None = None
    session: str | None = None
    group_name: str | None = None
    group_id: str | None = None
    sender_names: list[str] | None = None
    sender_ids: list[str] | None = None
    timeout: float | None = None
    poll_interval_seconds: float | None = None
    api_key: str | None = None
    clear_api_key: bool = False


class GeminiConfigUpdateBody(BaseModel):
    model: str | None = None
    custom_rules: str | None = None
    free_api_key: str | None = None
    clear_free_api_key: bool = False
    paid_api_key: str | None = None
    clear_paid_api_key: bool = False


class SettingsConfigBody(BaseModel):
    waha: WahaConfigUpdateBody | None = None
    gemini: GeminiConfigUpdateBody | None = None


class TranslationRuleBody(BaseModel):
    source: str
    target: str


class SettingsLanguagesBody(BaseModel):
    translations: list[TranslationRuleBody]


def _is_local_request(request: Request) -> bool:
    """Return True only for unproxied localhost requests (and unproxied Starlette TestClient)."""
    client_host = request.client.host if request.client else ""
    if is_direct_local_request(request.headers, client_host):
        return True
    if client_host == "testclient":
        lower_headers = {k.lower(): v for k, v in request.headers.items()}
        if (
            not lower_headers.get("cf-connecting-ip")
            and not lower_headers.get("cf-ray")
            and not lower_headers.get("x-forwarded-for")
            and lower_headers.get("host", "").split(":", 1)[0].lower()
            in ("testserver", "127.0.0.1", "localhost")
        ):
            return True
    return False


def create_app(
    data_dir: Path | str | None = None,
    *,
    access_token: str | None = None,
) -> FastAPI:
    """Build and configure the FastAPI shopping list application."""
    resolved_data = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR
    uploads_dir = resolved_data / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    store = ShoppingStore(resolved_data / "shopping.db")
    hub = ConnectionManager()
    expected_token = (access_token or "").strip() or None

    app = FastAPI(title="Family Shopping List", docs_url="/api/docs", redoc_url=None)
    app.state.data_dir = resolved_data
    app.state.store = store
    app.state.uploads_dir = uploads_dir
    app.state.access_token = expected_token
    install_token_gate(app, expected_token, cookie_name=ACCESS_COOKIE_NAME)

    # ------------------------------------------------------------------
    # Health & State
    # ------------------------------------------------------------------

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/state")
    async def get_state(request: Request) -> dict[str, Any]:
        payload = store.get_state()
        payload["translations"] = get_translation_rules(resolved_data)
        payload["is_local"] = _is_local_request(request)
        return payload

    # ------------------------------------------------------------------
    # Settings (Config & Translation Languages — local access only)
    # ------------------------------------------------------------------

    @app.get("/api/settings")
    async def get_settings(request: Request) -> dict[str, Any]:
        if not _is_local_request(request):
            raise HTTPException(
                status_code=403,
                detail="Settings are only available on the local version.",
            )
        return get_public_settings(
            resolved_data,
            access_token_active=bool(expected_token),
        )

    @app.put("/api/settings/config")
    async def update_settings_config(request: Request, body: SettingsConfigBody) -> dict[str, Any]:
        if not _is_local_request(request):
            raise HTTPException(
                status_code=403,
                detail="Settings are only available on the local version.",
            )
        try:
            save_config_section(resolved_data, body.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        await hub.broadcast_state_changed()
        return get_public_settings(
            resolved_data,
            access_token_active=bool(expected_token),
        )

    @app.put("/api/settings/languages")
    async def update_settings_languages(request: Request, body: SettingsLanguagesBody) -> dict[str, Any]:
        if not _is_local_request(request):
            raise HTTPException(
                status_code=403,
                detail="Settings are only available on the local version.",
            )
        try:
            save_translation_rules(
                resolved_data,
                [rule.model_dump() for rule in body.translations],
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        await hub.broadcast_state_changed()
        return get_public_settings(
            resolved_data,
            access_token_active=bool(expected_token),
        )

    # ------------------------------------------------------------------
    # Tab 1: Active Shopping List
    # ------------------------------------------------------------------

    @app.get("/api/shopping-list")
    async def get_shopping_list() -> list[dict[str, Any]]:
        return store.get_shopping_list()

    @app.post("/api/shopping-list")
    async def add_shopping_item(body: ShoppingAddBody) -> dict[str, Any]:
        try:
            item, added = store.add_to_shopping_list(
                name=body.name,
                item_id=body.item_id,
                quantity=body.quantity,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        await hub.broadcast_state_changed()
        return {"item": item, "added": added}

    @app.patch("/api/shopping-list/{item_id}")
    async def update_shopping_quantity(item_id: int, body: ShoppingQuantityBody) -> dict[str, Any]:
        item = store.update_shopping_quantity(item_id, body.quantity)
        if item is None:
            raise HTTPException(status_code=404, detail="Item is not on the shopping list.")
        await hub.broadcast_state_changed()
        return item

    @app.delete("/api/shopping-list/{item_id}")
    async def remove_shopping_item(item_id: int) -> dict[str, bool]:
        removed = store.remove_from_shopping_list(item_id)
        if not removed:
            raise HTTPException(status_code=404, detail="Item is not on the shopping list.")
        await hub.broadcast_state_changed()
        return {"removed": True}

    @app.post("/api/shopping-list/clear")
    async def clear_shopping_list() -> dict[str, int]:
        cleared = store.clear_shopping_list()
        await hub.broadcast_state_changed()
        return {"cleared": cleared}

    # ------------------------------------------------------------------
    # Tab 2: Master Catalog & Shared Item Details
    # ------------------------------------------------------------------

    @app.get("/api/items")
    async def list_items() -> list[dict[str, Any]]:
        return store.get_all_items()

    @app.post("/api/items")
    async def create_item(body: CatalogCreateBody) -> dict[str, Any]:
        try:
            item, created = store.create_catalog_item(body.name)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if created:
            await hub.broadcast_state_changed()
        return {"item": item, "created": created}

    @app.get("/api/items/export")
    async def export_items(format: Literal["zip", "json"] = "zip") -> Response:
        items = store.get_all_items()
        exported_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")

        if format == "json":
            payload = {
                "version": 1,
                "exported_at": exported_at,
                "items": [
                    {
                        "name": item["name"],
                        "notes": item.get("notes", ""),
                        "tags": item.get("tags", []),
                    }
                    for item in items
                ],
            }
            content = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
            return Response(
                content=content,
                media_type="application/json; charset=utf-8",
                headers={
                    "Content-Disposition": f'attachment; filename="shopping-items-{stamp}.json"'
                },
            )

        manifest_items: list[dict[str, Any]] = []
        buf = BytesIO()
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in items:
                exported_images: list[dict[str, str]] = []
                for img in item.get("images") or []:
                    fname = str(img.get("filename") or "")
                    img_path = resolve_upload_path(uploads_dir, fname)
                    if img_path is None:
                        continue
                    arc_path = f"images/{fname}"
                    zf.write(img_path, arcname=arc_path)
                    exported_images.append(
                        {
                            "archive_path": arc_path,
                            "original_name": str(img.get("original_name") or ""),
                        }
                    )
                manifest_items.append(
                    {
                        "name": item["name"],
                        "notes": item.get("notes", ""),
                        "tags": item.get("tags", []),
                        "images": exported_images,
                    }
                )

            manifest = {
                "version": 1,
                "exported_at": exported_at,
                "items": manifest_items,
            }
            zf.writestr(
                "items.json",
                json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8"),
            )

        return Response(
            content=buf.getvalue(),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="shopping-items-{stamp}.zip"'
            },
        )

    @app.post("/api/items/import")
    async def import_items(file: UploadFile = File(...)) -> dict[str, Any]:
        max_import_bytes = 100 * 1024 * 1024
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="Uploaded import file is empty.")
        if len(raw) > max_import_bytes:
            raise HTTPException(status_code=400, detail="Import file exceeds 100 MB limit.")

        def _extract_raw_entries(payload: Any) -> list[dict[str, Any]]:
            if isinstance(payload, dict) and isinstance(payload.get("items"), list):
                return [x for x in payload["items"] if isinstance(x, dict)]
            if isinstance(payload, list):
                return [x for x in payload if isinstance(x, dict)]
            raise HTTPException(
                status_code=400,
                detail="Import JSON must be an object with an 'items' list or a JSON array.",
            )

        def _existing_item_hashes(item_name: str) -> set[str]:
            target_norm = item_name.strip().casefold()
            hashes: set[str] = set()
            for existing in store.get_all_items():
                if existing["name"].strip().casefold() != target_norm:
                    continue
                for img in existing.get("images") or []:
                    path = resolve_upload_path(uploads_dir, str(img.get("filename") or ""))
                    if path is not None:
                        try:
                            hashes.add(hashlib.sha256(path.read_bytes()).hexdigest())
                        except OSError:
                            pass
                break
            return hashes

        fname_lower = (file.filename or "").lower()
        is_zip = fname_lower.endswith(".zip") or zipfile.is_zipfile(BytesIO(raw))

        saved_filenames: list[str] = []
        prepared_entries: list[dict[str, Any]] = []

        try:
            if is_zip:
                try:
                    zf = zipfile.ZipFile(BytesIO(raw), mode="r")
                except zipfile.BadZipFile as exc:
                    raise HTTPException(status_code=400, detail="Corrupted or invalid ZIP archive.") from exc

                with zf:
                    if "items.json" not in zf.namelist():
                        raise HTTPException(
                            status_code=400,
                            detail="ZIP archive is missing 'items.json'.",
                        )
                    try:
                        manifest = json.loads(zf.read("items.json").decode("utf-8-sig"))
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise HTTPException(status_code=400, detail="Invalid JSON in 'items.json'.") from exc

                    raw_entries = _extract_raw_entries(manifest)
                    member_names = set(zf.namelist())
                    seen_hashes_by_norm: dict[str, set[str]] = {}

                    for entry in raw_entries:
                        name = str(entry.get("name") or "").strip()
                        if not name:
                            continue
                        norm_name = name.casefold()
                        if norm_name not in seen_hashes_by_norm:
                            seen_hashes_by_norm[norm_name] = _existing_item_hashes(name)
                        known_hashes = seen_hashes_by_norm[norm_name]

                        imported_images: list[dict[str, Any]] = []
                        raw_images = entry.get("images")
                        if isinstance(raw_images, list):
                            for img_entry in raw_images:
                                if not isinstance(img_entry, dict):
                                    continue
                                arc_raw = str(img_entry.get("archive_path") or "").replace("\\", "/")
                                arc_parts = PurePosixPath(arc_raw).parts
                                if (
                                    not arc_raw
                                    or ".." in arc_parts
                                    or arc_parts[0] != "images"
                                    or arc_raw not in member_names
                                ):
                                    continue
                                img_bytes = zf.read(arc_raw)
                                if not img_bytes:
                                    continue
                                digest = hashlib.sha256(img_bytes).hexdigest()
                                if digest in known_hashes:
                                    continue

                                orig_name = str(
                                    img_entry.get("original_name") or PurePosixPath(arc_raw).name
                                )[:255]
                                if arc_raw.lower().endswith(".webp"):
                                    # Validate and preserve exported WebP bytes losslessly so re-imports deduplicate cleanly
                                    try:
                                        with Image.open(BytesIO(img_bytes)) as chk:
                                            chk.load()
                                            width, height = chk.size
                                        new_fname = f"{uuid.uuid4().hex}.webp"
                                        uploads_dir.mkdir(parents=True, exist_ok=True)
                                        (uploads_dir / new_fname).write_bytes(img_bytes)
                                        meta = {
                                            "filename": new_fname,
                                            "original_name": orig_name,
                                            "mime_type": "image/webp",
                                            "width": width,
                                            "height": height,
                                        }
                                    except (UnidentifiedImageError, OSError, ValueError):
                                        continue
                                else:
                                    try:
                                        meta = save_uploaded_image(
                                            img_bytes, uploads_dir, original_name=orig_name
                                        )
                                    except InvalidImageError:
                                        continue
                                saved_filenames.append(str(meta["filename"]))
                                known_hashes.add(digest)
                                imported_images.append(meta)

                        prepared_entries.append(
                            {
                                "name": name,
                                "notes": entry.get("notes", entry.get("description", "")),
                                "tags": entry.get("tags") if isinstance(entry.get("tags"), list) else [],
                                "images": imported_images,
                            }
                        )
            else:
                try:
                    parsed = json.loads(raw.decode("utf-8-sig"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise HTTPException(status_code=400, detail="Invalid JSON file.") from exc
                for entry in _extract_raw_entries(parsed):
                    name = str(entry.get("name") or "").strip()
                    if not name:
                        continue
                    prepared_entries.append(
                        {
                            "name": name,
                            "notes": entry.get("notes", entry.get("description", "")),
                            "tags": entry.get("tags") if isinstance(entry.get("tags"), list) else [],
                            "images": [],
                        }
                    )

            outcome = store.import_catalog_items(prepared_entries, source="import")
        except Exception:
            delete_upload_files(uploads_dir, saved_filenames)
            raise

        s = outcome["summary"]
        if s["added"] or s["updated"] or s["images_added"]:
            await hub.broadcast_state_changed()
        return outcome

    @app.get("/api/items/{item_id}")
    async def get_item(item_id: int) -> dict[str, Any]:
        item = store.get_item(item_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Item not found.")
        return item

    @app.patch("/api/items/{item_id}")
    async def update_item(item_id: int, body: ItemUpdateBody) -> dict[str, Any]:
        try:
            item = store.update_item(
                item_id,
                name=body.name,
                notes=body.notes,
                tags=body.tags,
            )
        except ItemConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if item is None:
            raise HTTPException(status_code=404, detail="Item not found.")
        await hub.broadcast_state_changed()
        return item

    @app.delete("/api/items/{item_id}")
    async def delete_item(item_id: int) -> dict[str, bool]:
        filenames = store.delete_catalog_item(item_id)
        if filenames is None:
            raise HTTPException(status_code=404, detail="Item not found.")
        delete_upload_files(uploads_dir, filenames)
        await hub.broadcast_state_changed()
        return {"deleted": True}

    # ------------------------------------------------------------------
    # Tags & Images
    # ------------------------------------------------------------------

    @app.get("/api/tags")
    async def list_tags() -> list[dict[str, Any]]:
        return store.get_all_tags()

    @app.get("/api/logs")
    async def list_logs(limit: int = 300) -> list[dict[str, Any]]:
        return store.get_logs(limit=limit)

    @app.post("/api/translate")
    async def translate_name(body: TranslateBody) -> dict[str, str]:
        try:
            return await translate_item_name(
                body.text,
                rules=get_translation_rules(resolved_data),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/items/{item_id}/images")
    async def upload_item_images(
        item_id: int,
        files: list[UploadFile] = File(...),
    ) -> dict[str, Any]:
        if store.get_item(item_id) is None:
            raise HTTPException(status_code=404, detail="Item not found.")
        if not files:
            raise HTTPException(status_code=400, detail="No image files provided.")

        saved_meta: list[dict[str, Any]] = []
        saved_filenames: list[str] = []
        try:
            for upload in files:
                data = await upload.read()
                meta = save_uploaded_image(data, uploads_dir, original_name=upload.filename or "")
                saved_meta.append(meta)
                saved_filenames.append(str(meta["filename"]))
        except InvalidImageError as exc:
            delete_upload_files(uploads_dir, saved_filenames)
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        updated_item = store.add_item_images(item_id, saved_meta)
        if updated_item is None:
            delete_upload_files(uploads_dir, saved_filenames)
            raise HTTPException(status_code=404, detail="Item not found.")

        await hub.broadcast_state_changed()
        return updated_item

    @app.delete("/api/images/{image_id}")
    async def delete_image(image_id: int) -> dict[str, Any]:
        result = store.delete_item_image(image_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Image not found.")
        item_id, filename = result
        delete_upload_files(uploads_dir, [filename])
        await hub.broadcast_state_changed()
        return {"deleted": True, "item_id": item_id}

    @app.get("/api/uploads/{filename}")
    async def serve_upload(filename: str) -> FileResponse:
        target = resolve_upload_path(uploads_dir, filename)
        if target is None:
            raise HTTPException(status_code=404, detail="Image not found.")
        return FileResponse(
            target,
            media_type="image/webp",
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )

    # ------------------------------------------------------------------
    # Tab 3: Bulk Add
    # ------------------------------------------------------------------

    @app.post("/api/bulk/preview")
    async def bulk_preview(body: BulkPreviewBody) -> dict[str, Any]:
        raw_items = parse_web_items_text(body.text)
        collapsed = collapse_parsed_items(raw_items)
        return {
            "raw_count": len(raw_items),
            "items": [
                {"name": item.name, "explicit_qty": item.explicit_qty}
                for item in collapsed
            ],
        }

    @app.post("/api/bulk/add")
    async def bulk_add(body: BulkAddBody) -> dict[str, Any]:
        parsed = parse_web_items_text(body.text)
        if not parsed:
            return {
                "results": [],
                "summary": {"added": 0, "updated": 0, "skipped": 0},
            }
        outcome = store.bulk_add_items(parsed, on_duplicate=body.on_duplicate)
        if outcome["summary"]["added"] or outcome["summary"]["updated"]:
            await hub.broadcast_state_changed()
        return outcome

    @app.post("/api/shopping-list/import-json")
    async def import_json_items(
        body: StructuredImportBody | list[StructuredImportItem],
    ) -> dict[str, Any]:
        if isinstance(body, list):
            raw_items = body
            source = "json"
        else:
            raw_items = body.items
            source = "whatsapp" if body.source.strip().lower() == "whatsapp" else "json"

        entries = [
            {
                "name": item.name,
                "quantity": item.quantity,
                "description": item.description,
            }
            for item in raw_items
        ]
        if not entries:
            return {
                "results": [],
                "summary": {"added": 0, "updated": 0, "skipped": 0, "notes_merged": 0},
            }
        outcome = store.import_structured_items(entries, source=source)
        s = outcome["summary"]
        if s["added"] or s["updated"] or s["notes_merged"]:
            await hub.broadcast_state_changed()
        return outcome

    # ------------------------------------------------------------------
    # Live Sync WebSocket
    # ------------------------------------------------------------------

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        if not is_websocket_authorized(ws, expected_token, cookie_name=ACCESS_COOKIE_NAME):
            await ws.close(code=1008)
            return
        await hub.connect(ws)
        try:
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            hub.disconnect(ws)
        except Exception:
            hub.disconnect(ws)

    # ------------------------------------------------------------------
    # Static Frontend & PWA
    # ------------------------------------------------------------------

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/manifest.json")
    async def manifest() -> FileResponse:
        path = STATIC_DIR / "manifest.json"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="manifest.json missing")
        return FileResponse(path, media_type="application/manifest+json")

    @app.get("/")
    async def index() -> FileResponse:
        path = STATIC_DIR / "index.html"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="index.html missing")
        return FileResponse(path, media_type="text/html")

    return app
