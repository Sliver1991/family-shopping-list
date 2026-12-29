"""SQLite WAL persistence layer for the family shopping list web app."""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import threading
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Sequence

from webapp.parser import ParsedWebItem, collapse_parsed_items

_INT_RE = re.compile(r"^\d+$")
_DEC_RE = re.compile(r"^\d+\.\d+$")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _norm(text: str) -> str:
    return text.strip().casefold()


def _merge_description(existing: str, incoming: str) -> str:
    """Merge an incoming item description into existing notes without duplicating it."""
    inc = (incoming or "").strip()
    if not inc:
        return existing or ""
    cur = existing or ""
    if not cur.strip():
        return inc
    if inc.casefold() in cur.casefold():
        return cur
    return f"{cur.rstrip()}\n{inc}"


def _increment_quantity(existing_qty: str, add_count: int) -> str:
    """Increment a free-text shopping list quantity safely."""
    current = (existing_qty or "").strip()
    if not current:
        return str(1 + add_count)
    if _INT_RE.fullmatch(current):
        return str(int(current) + add_count)
    if _DEC_RE.fullmatch(current):
        try:
            total = Decimal(current) + Decimal(add_count)
            normalized = total.normalize()
            text = format(normalized, "f")
            return text
        except InvalidOperation:
            pass
    return f"{current} + {add_count}"


class ItemConflictError(ValueError):
    """Raised when renaming an item collides with another existing item name."""


class ShoppingStore:
    """Thread-safe SQLite store backing both the active shopping list and master catalog."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextlib.contextmanager
    def _connection(self):
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connection() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    name_norm TEXT NOT NULL UNIQUE,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS shopping_list (
                    item_id INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
                    quantity TEXT NOT NULL DEFAULT '',
                    added_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    name_norm TEXT NOT NULL UNIQUE
                );

                CREATE TABLE IF NOT EXISTS item_tags (
                    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
                    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                    PRIMARY KEY (item_id, tag_id)
                );

                CREATE TABLE IF NOT EXISTS item_images (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
                    filename TEXT NOT NULL UNIQUE,
                    original_name TEXT NOT NULL DEFAULT '',
                    mime_type TEXT NOT NULL DEFAULT 'image/webp',
                    width INTEGER NOT NULL DEFAULT 0,
                    height INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS item_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    item_id INTEGER NOT NULL,
                    item_name TEXT NOT NULL,
                    action TEXT NOT NULL,
                    details TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_item_logs_id_desc ON item_logs (id DESC);
                """
            )
            conn.commit()

    def _fetch_items_map(
        self,
        conn: sqlite3.Connection,
        *,
        only_shopping_list: bool = False,
        item_id: int | None = None,
    ) -> list[dict[str, Any]]:
        where_clauses: list[str] = []
        params: list[Any] = []
        join_type = "INNER JOIN" if only_shopping_list else "LEFT JOIN"
        if item_id is not None:
            where_clauses.append("i.id = ?")
            params.append(item_id)
        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        rows = conn.execute(
            f"""
            SELECT
                i.id,
                i.name,
                i.notes,
                i.created_at,
                i.updated_at,
                s.item_id AS list_item_id,
                s.quantity AS list_quantity
            FROM items i
            {join_type} shopping_list s ON s.item_id = i.id
            {where_sql}
            """,
            params,
        ).fetchall()

        if not rows:
            return []

        ids = [int(r["id"]) for r in rows]
        placeholders = ",".join("?" for _ in ids)

        tags_by_item: dict[int, list[str]] = {i: [] for i in ids}
        tag_rows = conn.execute(
            f"""
            SELECT it.item_id, t.name
            FROM item_tags it
            INNER JOIN tags t ON t.id = it.tag_id
            WHERE it.item_id IN ({placeholders})
            """,
            ids,
        ).fetchall()
        for tr in tag_rows:
            tags_by_item[int(tr["item_id"])].append(str(tr["name"]))
        for tag_list in tags_by_item.values():
            tag_list.sort(key=lambda s: s.casefold())

        images_by_item: dict[int, list[dict[str, Any]]] = {i: [] for i in ids}
        img_rows = conn.execute(
            f"""
            SELECT id, item_id, filename, original_name, mime_type, width, height, created_at
            FROM item_images
            WHERE item_id IN ({placeholders})
            ORDER BY id ASC
            """,
            ids,
        ).fetchall()
        for ir in img_rows:
            fname = str(ir["filename"])
            images_by_item[int(ir["item_id"])].append(
                {
                    "id": int(ir["id"]),
                    "filename": fname,
                    "url": f"/api/uploads/{fname}",
                    "original_name": str(ir["original_name"]),
                    "width": int(ir["width"]),
                    "height": int(ir["height"]),
                    "created_at": str(ir["created_at"]),
                }
            )

        result: list[dict[str, Any]] = []
        for r in rows:
            iid = int(r["id"])
            in_list = r["list_item_id"] is not None
            result.append(
                {
                    "id": iid,
                    "name": str(r["name"]),
                    "notes": str(r["notes"]),
                    "tags": tags_by_item[iid],
                    "images": images_by_item[iid],
                    "in_shopping_list": in_list,
                    "quantity": str(r["list_quantity"]) if in_list and r["list_quantity"] is not None else "",
                    "created_at": str(r["created_at"]),
                    "updated_at": str(r["updated_at"]),
                }
            )
        result.sort(key=lambda entry: entry["name"].casefold())
        return result

    def _fetch_tags(self, conn: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = conn.execute(
            """
            SELECT t.id, t.name, COUNT(it.item_id) AS item_count
            FROM tags t
            LEFT JOIN item_tags it ON it.tag_id = t.id
            GROUP BY t.id
            HAVING item_count > 0
            """
        ).fetchall()
        tags = [
            {
                "id": int(r["id"]),
                "name": str(r["name"]),
                "count": int(r["item_count"]),
            }
            for r in rows
        ]
        tags.sort(key=lambda t: t["name"].casefold())
        return tags

    def _prune_orphan_tags(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            "DELETE FROM tags WHERE id NOT IN (SELECT DISTINCT tag_id FROM item_tags)"
        )

    def _insert_log(
        self,
        conn: sqlite3.Connection,
        *,
        item_id: int,
        item_name: str,
        action: str,
        details: dict[str, Any] | None = None,
        created_at: str | None = None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO item_logs (item_id, item_name, action, details, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                item_id,
                item_name,
                action,
                json.dumps(details or {}, ensure_ascii=False),
                created_at or _utc_now_iso(),
            ),
        )

    def _fetch_logs(self, conn: sqlite3.Connection, *, limit: int = 300) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 1000))
        rows = conn.execute(
            """
            SELECT id, item_id, item_name, action, details, created_at
            FROM item_logs
            ORDER BY id DESC
            LIMIT ?
            """,
            (safe_limit,),
        ).fetchall()
        logs: list[dict[str, Any]] = []
        for r in rows:
            try:
                parsed_details = json.loads(str(r["details"]))
                if not isinstance(parsed_details, dict):
                    parsed_details = {}
            except (json.JSONDecodeError, TypeError):
                parsed_details = {}
            logs.append(
                {
                    "id": int(r["id"]),
                    "item_id": int(r["item_id"]),
                    "item_name": str(r["item_name"]),
                    "action": str(r["action"]),
                    "details": parsed_details,
                    "created_at": str(r["created_at"]),
                }
            )
        return logs

    def _get_or_create_item_id(self, conn: sqlite3.Connection, raw_name: str) -> tuple[int, bool]:
        cleaned = raw_name.strip()
        if not cleaned:
            raise ValueError("Item name cannot be empty.")
        norm_name = _norm(cleaned)
        row = conn.execute(
            "SELECT id FROM items WHERE name_norm = ?", (norm_name,)
        ).fetchone()
        if row is not None:
            return int(row["id"]), False
        now = _utc_now_iso()
        cur = conn.execute(
            """
            INSERT INTO items (name, name_norm, notes, created_at, updated_at)
            VALUES (?, ?, '', ?, ?)
            """,
            (cleaned, norm_name, now, now),
        )
        return int(cur.lastrowid), True

    # ------------------------------------------------------------------
    # Read queries
    # ------------------------------------------------------------------

    def get_state(self) -> dict[str, Any]:
        """Return full snapshot of shopping list, catalog items, tags, and change logs."""
        with self._lock, self._connection() as conn:
            all_items = self._fetch_items_map(conn)
            shopping_list = [item for item in all_items if item["in_shopping_list"]]
            tags = self._fetch_tags(conn)
            logs = self._fetch_logs(conn, limit=300)
            return {
                "shopping_list": shopping_list,
                "all_items": all_items,
                "tags": tags,
                "logs": logs,
            }

    def get_logs(self, *, limit: int = 300) -> list[dict[str, Any]]:
        """Return recent master catalog change log entries (newest first)."""
        with self._lock, self._connection() as conn:
            return self._fetch_logs(conn, limit=limit)

    def get_shopping_list(self) -> list[dict[str, Any]]:
        with self._lock, self._connection() as conn:
            return self._fetch_items_map(conn, only_shopping_list=True)

    def get_all_items(self) -> list[dict[str, Any]]:
        with self._lock, self._connection() as conn:
            return self._fetch_items_map(conn)

    def get_item(self, item_id: int) -> dict[str, Any] | None:
        with self._lock, self._connection() as conn:
            found = self._fetch_items_map(conn, item_id=item_id)
            return found[0] if found else None

    def get_all_tags(self) -> list[dict[str, Any]]:
        with self._lock, self._connection() as conn:
            return self._fetch_tags(conn)

    # ------------------------------------------------------------------
    # Active shopping list mutations
    # ------------------------------------------------------------------

    def add_to_shopping_list(
        self,
        *,
        name: str | None = None,
        item_id: int | None = None,
        quantity: str = "",
    ) -> tuple[dict[str, Any], bool]:
        """Ensure an item is on the active shopping list (and in the master catalog)."""
        qty_clean = (quantity or "").strip()
        with self._lock, self._connection() as conn:
            if item_id is not None:
                row = conn.execute("SELECT id FROM items WHERE id = ?", (item_id,)).fetchone()
                if row is None:
                    raise KeyError(f"Item {item_id} not found.")
                resolved_id = int(row["id"])
            elif name is not None:
                resolved_id, created_catalog = self._get_or_create_item_id(conn, name)
                if created_catalog:
                    self._insert_log(
                        conn,
                        item_id=resolved_id,
                        item_name=name.strip(),
                        action="added",
                        details={"source": "individual"},
                    )
            else:
                raise ValueError("Provide either 'name' or 'item_id'.")

            existing = conn.execute(
                "SELECT item_id FROM shopping_list WHERE item_id = ?", (resolved_id,)
            ).fetchone()
            added = False
            if existing is None:
                conn.execute(
                    "INSERT INTO shopping_list (item_id, quantity, added_at) VALUES (?, ?, ?)",
                    (resolved_id, qty_clean, _utc_now_iso()),
                )
                added = True
            elif qty_clean:
                conn.execute(
                    "UPDATE shopping_list SET quantity = ? WHERE item_id = ?",
                    (qty_clean, resolved_id),
                )
            conn.commit()
            item = self._fetch_items_map(conn, item_id=resolved_id)[0]
            return item, added

    def update_shopping_quantity(self, item_id: int, quantity: str) -> dict[str, Any] | None:
        """Update free-text quantity for an item on the active shopping list."""
        with self._lock, self._connection() as conn:
            cur = conn.execute(
                "UPDATE shopping_list SET quantity = ? WHERE item_id = ?",
                ((quantity or "").strip(), item_id),
            )
            if cur.rowcount == 0:
                return None
            conn.commit()
            return self._fetch_items_map(conn, item_id=item_id)[0]

    def remove_from_shopping_list(self, item_id: int) -> bool:
        """Remove an item from the active shopping list without deleting catalog data."""
        with self._lock, self._connection() as conn:
            cur = conn.execute("DELETE FROM shopping_list WHERE item_id = ?", (item_id,))
            conn.commit()
            return cur.rowcount > 0

    def clear_shopping_list(self) -> int:
        """Clear all items from the active shopping list (catalog remains intact)."""
        with self._lock, self._connection() as conn:
            cur = conn.execute("DELETE FROM shopping_list")
            conn.commit()
            return cur.rowcount

    # ------------------------------------------------------------------
    # Shared catalog & item detail mutations
    # ------------------------------------------------------------------

    def create_catalog_item(self, name: str) -> tuple[dict[str, Any], bool]:
        """Create a catalog item directly (idempotent by case-insensitive name)."""
        with self._lock, self._connection() as conn:
            item_id, created = self._get_or_create_item_id(conn, name)
            if created:
                self._insert_log(
                    conn,
                    item_id=item_id,
                    item_name=name.strip(),
                    action="added",
                    details={"source": "individual"},
                )
            conn.commit()
            item = self._fetch_items_map(conn, item_id=item_id)[0]
            return item, created

    def update_item(
        self,
        item_id: int,
        *,
        name: str | None = None,
        notes: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any] | None:
        """Update item name, notes, and/or tag list. Prunes orphan tags automatically."""
        with self._lock, self._connection() as conn:
            existing = conn.execute(
                "SELECT id, name, notes FROM items WHERE id = ?", (item_id,)
            ).fetchone()
            if existing is None:
                return None

            old_name = str(existing["name"])
            old_notes = str(existing["notes"])
            final_name = old_name
            pending_logs: list[tuple[str, dict[str, Any]]] = []
            updates: list[str] = []
            params: list[Any] = []

            if name is not None:
                cleaned_name = name.strip()
                if not cleaned_name:
                    raise ValueError("Item name cannot be empty.")
                new_norm = _norm(cleaned_name)
                conflict = conn.execute(
                    "SELECT id FROM items WHERE name_norm = ? AND id != ?",
                    (new_norm, item_id),
                ).fetchone()
                if conflict is not None:
                    raise ItemConflictError("An item with this name already exists.")
                updates.extend(["name = ?", "name_norm = ?"])
                params.extend([cleaned_name, new_norm])
                if cleaned_name != old_name:
                    final_name = cleaned_name
                    pending_logs.append(("renamed", {"old": old_name, "new": cleaned_name}))

            if notes is not None:
                updates.append("notes = ?")
                params.append(notes)
                if notes != old_notes:
                    pending_logs.append(("notes_updated", {"old": old_notes, "new": notes}))

            if tags is not None:
                old_tag_rows = conn.execute(
                    """
                    SELECT t.name
                    FROM item_tags it
                    INNER JOIN tags t ON t.id = it.tag_id
                    WHERE it.item_id = ?
                    """,
                    (item_id,),
                ).fetchall()
                old_tags_by_norm = {_norm(str(r["name"])): str(r["name"]) for r in old_tag_rows}

                deduped: list[tuple[str, str]] = []
                seen: set[str] = set()
                for raw_tag in tags:
                    if not isinstance(raw_tag, str):
                        continue
                    cleaned_tag = raw_tag.strip()
                    if not cleaned_tag:
                        continue
                    tnorm = _norm(cleaned_tag)
                    if tnorm in seen:
                        continue
                    seen.add(tnorm)
                    deduped.append((cleaned_tag, tnorm))

                new_tags_by_norm: dict[str, str] = {}
                conn.execute("DELETE FROM item_tags WHERE item_id = ?", (item_id,))
                for tag_name, tag_norm in deduped:
                    row = conn.execute(
                        "SELECT id, name FROM tags WHERE name_norm = ?", (tag_norm,)
                    ).fetchone()
                    if row is not None:
                        tag_id = int(row["id"])
                        canonical_tag = str(row["name"])
                    else:
                        cur = conn.execute(
                            "INSERT INTO tags (name, name_norm) VALUES (?, ?)",
                            (tag_name, tag_norm),
                        )
                        tag_id = int(cur.lastrowid)
                        canonical_tag = tag_name
                    new_tags_by_norm[tag_norm] = canonical_tag
                    conn.execute(
                        "INSERT OR IGNORE INTO item_tags (item_id, tag_id) VALUES (?, ?)",
                        (item_id, tag_id),
                    )
                self._prune_orphan_tags(conn)

                added_tags = sorted(
                    (new_tags_by_norm[k] for k in new_tags_by_norm if k not in old_tags_by_norm),
                    key=str.casefold,
                )
                removed_tags = sorted(
                    (old_tags_by_norm[k] for k in old_tags_by_norm if k not in new_tags_by_norm),
                    key=str.casefold,
                )
                if added_tags or removed_tags:
                    pending_logs.append(
                        ("tags_updated", {"added": added_tags, "removed": removed_tags})
                    )

            now = _utc_now_iso()
            updates.append("updated_at = ?")
            params.append(now)
            params.append(item_id)
            conn.execute(
                f"UPDATE items SET {', '.join(updates)} WHERE id = ?",
                params,
            )
            for action, details in pending_logs:
                self._insert_log(
                    conn,
                    item_id=item_id,
                    item_name=final_name,
                    action=action,
                    details=details,
                    created_at=now,
                )
            conn.commit()
            return self._fetch_items_map(conn, item_id=item_id)[0]

    def delete_catalog_item(self, item_id: int) -> list[str] | None:
        """Delete an item permanently from catalog & active list. Returns image filenames."""
        with self._lock, self._connection() as conn:
            existing = conn.execute(
                "SELECT id, name FROM items WHERE id = ?", (item_id,)
            ).fetchone()
            if existing is None:
                return None
            item_name = str(existing["name"])
            img_rows = conn.execute(
                "SELECT filename FROM item_images WHERE item_id = ?", (item_id,)
            ).fetchall()
            filenames = [str(r["filename"]) for r in img_rows]
            conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
            self._prune_orphan_tags(conn)
            self._insert_log(
                conn,
                item_id=item_id,
                item_name=item_name,
                action="deleted",
                details={},
            )
            conn.commit()
            return filenames

    # ------------------------------------------------------------------
    # Images
    # ------------------------------------------------------------------

    def add_item_images(
        self,
        item_id: int,
        metas: Sequence[dict[str, Any]],
    ) -> dict[str, Any] | None:
        """Persist one or more uploaded images for an item with a single change log entry."""
        if not metas:
            return self.get_item(item_id)
        with self._lock, self._connection() as conn:
            existing = conn.execute(
                "SELECT id, name FROM items WHERE id = ?", (item_id,)
            ).fetchone()
            if existing is None:
                return None
            now = _utc_now_iso()
            names: list[str] = []
            for meta in metas:
                orig = str(meta.get("original_name") or "")
                if orig:
                    names.append(orig)
                conn.execute(
                    """
                    INSERT INTO item_images (item_id, filename, original_name, mime_type, width, height, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item_id,
                        str(meta["filename"]),
                        orig,
                        str(meta["mime_type"]),
                        int(meta["width"]),
                        int(meta["height"]),
                        now,
                    ),
                )
            conn.execute("UPDATE items SET updated_at = ? WHERE id = ?", (now, item_id))
            self._insert_log(
                conn,
                item_id=item_id,
                item_name=str(existing["name"]),
                action="photo_added",
                details={"count": len(metas), "names": names},
                created_at=now,
            )
            conn.commit()
            return self._fetch_items_map(conn, item_id=item_id)[0]

    def add_item_image(
        self,
        item_id: int,
        *,
        filename: str,
        original_name: str,
        mime_type: str,
        width: int,
        height: int,
    ) -> dict[str, Any] | None:
        return self.add_item_images(
            item_id,
            [
                {
                    "filename": filename,
                    "original_name": original_name,
                    "mime_type": mime_type,
                    "width": width,
                    "height": height,
                }
            ],
        )

    def delete_item_image(self, image_id: int) -> tuple[int, str] | None:
        with self._lock, self._connection() as conn:
            row = conn.execute(
                """
                SELECT img.item_id, img.filename, img.original_name, i.name AS item_name
                FROM item_images img
                INNER JOIN items i ON i.id = img.item_id
                WHERE img.id = ?
                """,
                (image_id,),
            ).fetchone()
            if row is None:
                return None
            item_id = int(row["item_id"])
            filename = str(row["filename"])
            original_name = str(row["original_name"])
            item_name = str(row["item_name"])
            now = _utc_now_iso()
            conn.execute("DELETE FROM item_images WHERE id = ?", (image_id,))
            conn.execute("UPDATE items SET updated_at = ? WHERE id = ?", (now, item_id))
            self._insert_log(
                conn,
                item_id=item_id,
                item_name=item_name,
                action="photo_removed",
                details={"original_name": original_name},
                created_at=now,
            )
            conn.commit()
            return item_id, filename

    # ------------------------------------------------------------------
    # Bulk add (Tab 3)
    # ------------------------------------------------------------------

    def bulk_add_items(
        self,
        parsed_items: Sequence[ParsedWebItem],
        *,
        on_duplicate: str = "skip",
    ) -> dict[str, Any]:
        """Add parsed bulk items to both catalog and shopping list."""
        if on_duplicate not in ("skip", "increment"):
            raise ValueError("on_duplicate must be 'skip' or 'increment'.")

        batch = collapse_parsed_items(parsed_items)
        results: list[dict[str, Any]] = []
        added = updated = skipped = 0

        with self._lock, self._connection() as conn:
            now = _utc_now_iso()
            for entry in batch:
                item_id, created_catalog = self._get_or_create_item_id(conn, entry.name)
                if created_catalog:
                    self._insert_log(
                        conn,
                        item_id=item_id,
                        item_name=entry.name.strip(),
                        action="added",
                        details={"source": "bulk"},
                        created_at=now,
                    )
                existing_row = conn.execute(
                    "SELECT quantity FROM shopping_list WHERE item_id = ?", (item_id,)
                ).fetchone()
                canonical_name = str(
                    conn.execute("SELECT name FROM items WHERE id = ?", (item_id,)).fetchone()["name"]
                )

                if existing_row is None:
                    initial_qty = str(entry.explicit_qty) if entry.explicit_qty is not None else ""
                    conn.execute(
                        "INSERT INTO shopping_list (item_id, quantity, added_at) VALUES (?, ?, ?)",
                        (item_id, initial_qty, now),
                    )
                    added += 1
                    results.append(
                        {
                            "item_id": item_id,
                            "name": canonical_name,
                            "action": "created",
                            "quantity": initial_qty,
                        }
                    )
                elif on_duplicate == "skip":
                    skipped += 1
                    results.append(
                        {
                            "item_id": item_id,
                            "name": canonical_name,
                            "action": "skipped",
                            "quantity": str(existing_row["quantity"]),
                        }
                    )
                else:
                    inc = entry.explicit_qty if entry.explicit_qty is not None else 1
                    prev_qty = str(existing_row["quantity"])
                    new_qty = _increment_quantity(prev_qty, inc)
                    conn.execute(
                        "UPDATE shopping_list SET quantity = ? WHERE item_id = ?",
                        (new_qty, item_id),
                    )
                    updated += 1
                    results.append(
                        {
                            "item_id": item_id,
                            "name": canonical_name,
                            "action": "updated",
                            "previous_quantity": prev_qty,
                            "quantity": new_qty,
                        }
                    )

            conn.commit()

        return {
            "results": results,
            "summary": {"added": added, "updated": updated, "skipped": skipped},
        }

    # ------------------------------------------------------------------
    # Structured JSON import (WhatsApp listener / external JSON callers)
    # ------------------------------------------------------------------

    def import_structured_items(
        self,
        entries: Sequence[dict[str, Any]],
        *,
        source: str = "json",
    ) -> dict[str, Any]:
        """Import structured ``{name, quantity, description}`` items with description merging.

        - Creates catalog entries if missing (logging ``added`` with ``source``).
        - Merges any non-empty ``description`` into ``items.notes`` (logging ``notes_updated``
          only when notes actually change).
        - Adds items to ``shopping_list``: fills quantity if not on list or if existing
          quantity is blank; keeps existing non-blank quantity otherwise.
        """
        results: list[dict[str, Any]] = []
        added = updated = skipped = notes_merged = 0

        with self._lock, self._connection() as conn:
            now = _utc_now_iso()
            for entry in entries:
                raw_name = str(entry.get("name") or "").strip()
                if not raw_name:
                    continue
                qty_clean = str(entry.get("quantity") or "").strip()
                desc_clean = str(entry.get("description") or "").strip()

                item_id, created_catalog = self._get_or_create_item_id(conn, raw_name)
                row = conn.execute(
                    "SELECT name, notes FROM items WHERE id = ?", (item_id,)
                ).fetchone()
                canonical_name = str(row["name"])
                old_notes = str(row["notes"])

                if created_catalog:
                    self._insert_log(
                        conn,
                        item_id=item_id,
                        item_name=canonical_name,
                        action="added",
                        details={"source": source},
                        created_at=now,
                    )

                description_merged = False
                if desc_clean:
                    merged_notes = _merge_description(old_notes, desc_clean)
                    if merged_notes != old_notes:
                        conn.execute(
                            "UPDATE items SET notes = ?, updated_at = ? WHERE id = ?",
                            (merged_notes, now, item_id),
                        )
                        self._insert_log(
                            conn,
                            item_id=item_id,
                            item_name=canonical_name,
                            action="notes_updated",
                            details={"old": old_notes, "new": merged_notes},
                            created_at=now,
                        )
                        description_merged = True
                        notes_merged += 1

                existing_list = conn.execute(
                    "SELECT quantity FROM shopping_list WHERE item_id = ?", (item_id,)
                ).fetchone()
                if existing_list is None:
                    conn.execute(
                        "INSERT INTO shopping_list (item_id, quantity, added_at) VALUES (?, ?, ?)",
                        (item_id, qty_clean, now),
                    )
                    added += 1
                    results.append(
                        {
                            "item_id": item_id,
                            "name": canonical_name,
                            "action": "created",
                            "quantity": qty_clean,
                            "description_merged": description_merged,
                        }
                    )
                else:
                    existing_qty = str(existing_list["quantity"] or "")
                    if not existing_qty.strip() and qty_clean:
                        conn.execute(
                            "UPDATE shopping_list SET quantity = ? WHERE item_id = ?",
                            (qty_clean, item_id),
                        )
                        updated += 1
                        results.append(
                            {
                                "item_id": item_id,
                                "name": canonical_name,
                                "action": "updated",
                                "quantity": qty_clean,
                                "description_merged": description_merged,
                            }
                        )
                    else:
                        skipped += 1
                        results.append(
                            {
                                "item_id": item_id,
                                "name": canonical_name,
                                "action": "skipped",
                                "quantity": existing_qty,
                                "description_merged": description_merged,
                            }
                        )

            conn.commit()

        return {
            "results": results,
            "summary": {
                "added": added,
                "updated": updated,
                "skipped": skipped,
                "notes_merged": notes_merged,
            },
        }

    def import_catalog_items(
        self,
        entries: Sequence[dict[str, Any]],
        *,
        source: str = "import",
    ) -> dict[str, Any]:
        """Non-destructively import/merge items into the master catalog (never alters shopping_list).

        Each entry may contain ``name``, ``notes`` (or ``description``), ``tags`` (list[str]),
        and ``images`` (list of already-saved image metadata dicts).
        """
        added = updated = unchanged = images_added = 0

        with self._lock, self._connection() as conn:
            now = _utc_now_iso()
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                raw_name = str(entry.get("name") or "").strip()
                if not raw_name:
                    continue

                item_id, created_catalog = self._get_or_create_item_id(conn, raw_name)
                row = conn.execute(
                    "SELECT name, notes FROM items WHERE id = ?", (item_id,)
                ).fetchone()
                canonical_name = str(row["name"])
                old_notes = str(row["notes"])
                item_changed = False

                if created_catalog:
                    self._insert_log(
                        conn,
                        item_id=item_id,
                        item_name=canonical_name,
                        action="added",
                        details={"source": source},
                        created_at=now,
                    )

                # Merge notes / description
                raw_notes = entry.get("notes")
                if raw_notes is None:
                    raw_notes = entry.get("description")
                incoming_notes = str(raw_notes or "").strip()
                if incoming_notes:
                    merged_notes = _merge_description(old_notes, incoming_notes)
                    if merged_notes != old_notes:
                        conn.execute(
                            "UPDATE items SET notes = ?, updated_at = ? WHERE id = ?",
                            (merged_notes, now, item_id),
                        )
                        self._insert_log(
                            conn,
                            item_id=item_id,
                            item_name=canonical_name,
                            action="notes_updated",
                            details={"old": old_notes, "new": merged_notes},
                            created_at=now,
                        )
                        item_changed = True

                # Union tags (case-insensitive dedup, preserving canonical casing)
                raw_tags = entry.get("tags")
                if isinstance(raw_tags, list) and raw_tags:
                    old_tag_rows = conn.execute(
                        """
                        SELECT t.name
                        FROM item_tags it
                        INNER JOIN tags t ON t.id = it.tag_id
                        WHERE it.item_id = ?
                        """,
                        (item_id,),
                    ).fetchall()
                    existing_norms = {_norm(str(r["name"])) for r in old_tag_rows}
                    newly_added_tags: list[str] = []

                    for raw_tag in raw_tags:
                        if not isinstance(raw_tag, str):
                            continue
                        cleaned_tag = raw_tag.strip()
                        if not cleaned_tag:
                            continue
                        tnorm = _norm(cleaned_tag)
                        if tnorm in existing_norms:
                            continue
                        tag_row = conn.execute(
                            "SELECT id, name FROM tags WHERE name_norm = ?", (tnorm,)
                        ).fetchone()
                        if tag_row is not None:
                            tag_id = int(tag_row["id"])
                            canonical_tag = str(tag_row["name"])
                        else:
                            cur = conn.execute(
                                "INSERT INTO tags (name, name_norm) VALUES (?, ?)",
                                (cleaned_tag, tnorm),
                            )
                            tag_id = int(cur.lastrowid)
                            canonical_tag = cleaned_tag
                        conn.execute(
                            "INSERT OR IGNORE INTO item_tags (item_id, tag_id) VALUES (?, ?)",
                            (item_id, tag_id),
                        )
                        existing_norms.add(tnorm)
                        newly_added_tags.append(canonical_tag)

                    if newly_added_tags:
                        newly_added_tags.sort(key=str.casefold)
                        conn.execute("UPDATE items SET updated_at = ? WHERE id = ?", (now, item_id))
                        self._insert_log(
                            conn,
                            item_id=item_id,
                            item_name=canonical_name,
                            action="tags_updated",
                            details={"added": newly_added_tags, "removed": []},
                            created_at=now,
                        )
                        item_changed = True

                # Insert newly saved images
                raw_images = entry.get("images")
                if isinstance(raw_images, list) and raw_images:
                    saved_names: list[str] = []
                    for meta in raw_images:
                        if not isinstance(meta, dict) or not meta.get("filename"):
                            continue
                        orig = str(meta.get("original_name") or "")
                        if orig:
                            saved_names.append(orig)
                        conn.execute(
                            """
                            INSERT INTO item_images (item_id, filename, original_name, mime_type, width, height, created_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                item_id,
                                str(meta["filename"]),
                                orig,
                                str(meta.get("mime_type") or "image/webp"),
                                int(meta.get("width") or 0),
                                int(meta.get("height") or 0),
                                now,
                            ),
                        )
                        images_added += 1
                    conn.execute("UPDATE items SET updated_at = ? WHERE id = ?", (now, item_id))
                    self._insert_log(
                        conn,
                        item_id=item_id,
                        item_name=canonical_name,
                        action="photo_added",
                        details={"count": len(raw_images), "names": saved_names},
                        created_at=now,
                    )
                    item_changed = True

                if created_catalog:
                    added += 1
                elif item_changed:
                    updated += 1
                else:
                    unchanged += 1

            conn.commit()

        return {
            "summary": {
                "added": added,
                "updated": updated,
                "unchanged": unchanged,
                "images_added": images_added,
            }
        }
