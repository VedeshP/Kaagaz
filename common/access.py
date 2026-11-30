"""Optional access key for a public deployment.

KAAGAZ_STUDIO_KEY unset (local demo): everything is open. Set (Render): the officer side (Studio, spec
changes, applications) and the raw MCP endpoint need the key, sent as the X-Kaagaz-Key header (services)
or as the cookie the Studio's unlock screen sets (browser). The citizen app stays open.

KAAGAZ_DEMO_LOGIN=1 adds a one-click demo user for judges: a separate, weaker cookie. The officer key is never
sent to the browser. What the demo user may do is listed in govapi/studio.py (DEMO_ALLOWED).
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


def demo_enabled() -> bool:
    return bool(key()) and (os.getenv("KAAGAZ_DEMO_LOGIN") or "").strip() == "1"


def demo_cookie_value() -> str:
    return hmac.new(key().encode(), b"kaagaz-demo-user", hashlib.sha256).hexdigest()


def role(request) -> str | None:
    """"officer" (key, or no lock configured), "demo", or None."""
    if key_ok(request):
        return "officer"
    cookie = request.cookies.get(COOKIE, "").encode()
    return "demo" if demo_enabled() and hmac.compare_digest(cookie, demo_cookie_value().encode()) else None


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
