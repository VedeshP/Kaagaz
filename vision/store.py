"""Image store: uploads are saved by content hash; the id is the first 16 hex chars of sha256.

The demo documents in data/documents/ are indexed the same way, so uploading a demo image
from a phone gallery resolves to the same id (and the same cached extraction).
"""

from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UPLOADS = ROOT / "data" / "uploads"
DEMO_DOCS = ROOT / "data" / "documents"
IMAGE_ID = re.compile(r"^[0-9a-f]{16}$")
EXTS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/heic": ".heic"}
MIME = {v: k for k, v in EXTS.items()} | {".jpeg": "image/jpeg"}
MAX_BYTES = 15 * 1024 * 1024


def image_id_for(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def sniff_mime(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1"):
        return "image/heic"
    return None


def save_upload(data: bytes) -> dict:
    """Store image bytes; returns {image_id, mime, size}. Raises ValueError for non-images."""
    if len(data) > MAX_BYTES:
        raise ValueError("image too large (max 15 MB)")
    mime = sniff_mime(data)
    if not mime:
        raise ValueError("not a JPEG, PNG, WEBP or HEIC image")
    image_id = image_id_for(data)
    if not find(image_id):
        UPLOADS.mkdir(parents=True, exist_ok=True)
        (UPLOADS / f"{image_id}{EXTS[mime]}").write_bytes(data)
    return {"image_id": image_id, "mime": mime, "size": len(data)}


@lru_cache(maxsize=1)
def demo_index() -> dict[str, Path]:
    return {image_id_for(p.read_bytes()): p for p in sorted(DEMO_DOCS.glob("*/*.png"))}


def find(image_id: str) -> Path | None:
    """Path of a stored image, or None. Only well-formed ids are looked up (no path tricks)."""
    if not IMAGE_ID.match(image_id or ""):
        return None
    if UPLOADS.is_dir():
        for p in UPLOADS.glob(f"{image_id}.*"):
            return p
    return demo_index().get(image_id)


def load(image_id: str) -> tuple[bytes, str]:
    path = find(image_id)
    if path is None:
        raise KeyError(f"unknown image_id '{image_id}'")
    data = path.read_bytes()
    return data, sniff_mime(data) or MIME.get(path.suffix.lower(), "image/png")
