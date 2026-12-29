"""Pillow image upload validator, EXIF-safe resizer/optimizer, and safe file cleanup (requires pillow).

Exports: MAX_IMAGE_BYTES, MAX_DIMENSION, SAFE_FILENAME_RE, InvalidImageError,
save_uploaded_image, resolve_upload_path, delete_upload_files.
Inputs: raw image bytes, uploads directory Path/str, optional size/dimension/quality/format settings.
Returns: saved file metadata dict, validated Path | None, or None on deletion.
"""

from __future__ import annotations

import re
import uuid
from io import BytesIO
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_DIMENSION = 1600
SAFE_FILENAME_RE = re.compile(r"^[a-f0-9]{32}\.(?:webp|jpg|jpeg|png)$")


class InvalidImageError(ValueError):
    """Raised when uploaded file bytes are empty, oversized, or not a valid image."""


def save_uploaded_image(
    data: bytes,
    uploads_dir: Path | str,
    original_name: str = "",
    *,
    max_bytes: int = MAX_IMAGE_BYTES,
    max_dimension: int = MAX_DIMENSION,
    quality: int = 82,
    output_format: str = "WEBP",
) -> dict[str, object]:
    """Validate, EXIF-orient, downscale, and save uploaded image bytes safely."""
    if not data:
        raise InvalidImageError("Uploaded image file is empty.")
    if len(data) > max_bytes:
        mb = max_bytes / (1024 * 1024)
        raise InvalidImageError(f"Image file exceeds the {mb:g} MB size limit.")

    fmt = (output_format or "WEBP").strip().upper()
    ext_map = {"WEBP": "webp", "JPEG": "jpg", "JPG": "jpg", "PNG": "png"}
    if fmt not in ext_map:
        raise ValueError(f"Unsupported output_format: {output_format!r}")
    if fmt == "JPG":
        fmt = "JPEG"
    ext = ext_map[fmt]
    mime_type = "image/jpeg" if fmt == "JPEG" else f"image/{ext}"

    target_dir = Path(uploads_dir)
    try:
        with Image.open(BytesIO(data)) as raw_img:
            raw_img.load()
            img = ImageOps.exif_transpose(raw_img)
            if fmt == "JPEG":
                if img.mode != "RGB":
                    img = img.convert("RGB")
            elif img.mode not in ("RGB", "RGBA"):
                has_alpha = (
                    img.mode in ("LA", "PA")
                    or (img.mode == "P" and "transparency" in img.info)
                )
                img = img.convert("RGBA" if has_alpha else "RGB")
            img.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)

            target_dir.mkdir(parents=True, exist_ok=True)
            filename = f"{uuid.uuid4().hex}.{ext}"
            target = target_dir / filename
            save_kwargs: dict[str, object] = {}
            if fmt == "WEBP":
                save_kwargs = {"quality": quality, "method": 4}
            elif fmt == "JPEG":
                save_kwargs = {"quality": quality, "optimize": True}
            img.save(target, format=fmt, **save_kwargs)
            width, height = img.size
    except InvalidImageError:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise InvalidImageError("Unsupported or corrupted image file.") from exc

    safe_orig = (original_name or "").replace("\\", "/").split("/")[-1][:255]
    return {
        "filename": filename,
        "original_name": safe_orig,
        "mime_type": mime_type,
        "width": width,
        "height": height,
    }


def resolve_upload_path(uploads_dir: Path | str, filename: str) -> Path | None:
    """Validate a stored upload filename and return its existing Path if inside uploads_dir."""
    if not SAFE_FILENAME_RE.match(filename):
        return None
    root = Path(uploads_dir).resolve()
    candidate = (root / filename).resolve()
    if root not in candidate.parents:
        return None
    return candidate if candidate.is_file() else None


def delete_upload_files(uploads_dir: Path | str, filenames: Iterable[str]) -> None:
    """Safely remove validated uploaded image files from disk."""
    root = Path(uploads_dir).resolve()
    for name in filenames:
        if not name or not SAFE_FILENAME_RE.match(name):
            continue
        candidate = (root / name).resolve()
        if root in candidate.parents:
            try:
                candidate.unlink(missing_ok=True)
            except OSError:
                pass
