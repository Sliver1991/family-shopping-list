"""Atomic JSON read/write and collision-safe timestamped file archiving (stdlib only).

Exports: atomic_write_json, read_json, archive_existing_file.
Inputs: file Path/str, JSON-serializable payload or default fallback, archive directory, optional format options.
Returns: written/archived Path (or None if source file did not exist), or decoded JSON data / default.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
from datetime import datetime
from pathlib import Path
from typing import Any


def atomic_write_json(
    path: str | Path,
    payload: Any,
    *,
    indent: int | None = 2,
    ensure_ascii: bool = False,
    trailing_newline: bool = False,
) -> Path:
    """Write JSON atomically via a unique sibling temp file and `os.replace`."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f"{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with tmp_path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=indent, ensure_ascii=ensure_ascii)
            if trailing_newline:
                handle.write("\n")
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return target


def read_json(path: str | Path, default: Any = None) -> Any:
    """Read and decode a JSON file, returning `default` if missing, unreadable, or invalid."""
    target = Path(path)
    if not target.exists():
        return default
    try:
        with target.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return default


def archive_existing_file(
    path: str | Path,
    archive_dir: str | Path,
    *,
    timestamp_fmt: str = "%Y%m%d_%H%M%S",
) -> Path | None:
    """Move an existing file into `archive_dir` with a collision-safe timestamp suffix."""
    source = Path(path)
    if not source.exists():
        return None
    dest_dir = Path(archive_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime(timestamp_fmt)
    dest = dest_dir / f"{source.stem}_{stamp}{source.suffix}"
    counter = 1
    while dest.exists():
        dest = dest_dir / f"{source.stem}_{stamp}_{counter}{source.suffix}"
        counter += 1
    shutil.move(str(source), str(dest))
    return dest
