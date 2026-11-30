"""Optional access key for a public deployment.

KAAGAZ_STUDIO_KEY unset (local demo): everything is open. Set (Render): the officer side (Studio, spec
changes, applications) and the raw MCP endpoint need the key, sent as the X-Kaagaz-Key header (services)
or as the cookie the Studio's unlock screen sets (browser). The citizen app stays open.
"""

from __future__ import annotations

import hashlib
import hmac
import os

COOKIE = "kaagaz_studio"
HEADER = "x-kaagaz-key"


def key() -> str:
    return (os.getenv("KAAGAZ_STUDIO_KEY") or "").strip()


def cookie_value() -> str:
    return hmac.new(key().encode(), b"kaagaz-studio", hashlib.sha256).hexdigest()


def matches(value: str) -> bool:
    return hmac.compare_digest(value.encode(), key().encode())


def key_ok(request) -> bool:
    if not key():
        return True
    if matches(request.headers.get(HEADER, "")):
        return True
    return hmac.compare_digest(request.cookies.get(COOKIE, "").encode(), cookie_value().encode())


def headers() -> dict[str, str]:
    return {HEADER: key()} if key() else {}
