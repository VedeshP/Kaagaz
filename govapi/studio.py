"""Everything the Studio (officer console) needs besides the registry itself.

- access gate (only when KAAGAZ_STUDIO_KEY is set) and the unlock endpoint
- /studio/live/*: same-origin proxy to the MCP server's live view
- /studio/samples: demo rule files to upload; /studio/reset: back to the starting state
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections import defaultdict, deque
from pathlib import Path

import httpx
import yaml
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from common import access

from . import db
from .seed import seed

log = logging.getLogger("kaagaz.govapi")
router = APIRouter(prefix="/studio", tags=["Studio (officer console)"])
SAMPLES = Path(__file__).resolve().parent.parent / "specs" / "samples"
GUARDED = ("/services", "/applications", "/analytics", "/studio/")
_tasks: set[asyncio.Task] = set()

# What the one-click demo user may do: everything the demo guide shows, and nothing else. Not deleting services,
# not clearing applications, and (in govapi/applications.py) only applications of the fictional sample people.
DEMO_ALLOWED = [(method, re.compile(pattern)) for method, pattern in (
    ("POST", r"/services/specs(/validate)?"),
    ("POST", r"/services/[a-z0-9_]+/(publish|unpublish)"),
    ("GET", r"/applications(/[A-Z0-9-]+)?"),
    ("PATCH", r"/applications/[A-Z0-9-]+"),
    ("GET", r"/analytics/rejections"),
    ("GET", r"/studio/(samples|live/state|live/events)"),
    ("POST", r"/studio/reset"),
    ("POST", r"/studio/live/call"),
)]
DEMO_MAX_BODY = 100_000
DEMO_WRITES_PER_MINUTE = 40
DEMO_BLOCKED_TOOLS = {"extract_document"}  # costs AI credit
_demo_hits: dict[str, deque] = defaultdict(deque)


def demo_refusal(request: Request, path: str) -> tuple[int, str] | None:
    if not any(request.method == m and p.fullmatch(path) for m, p in DEMO_ALLOWED):
        return 403, "The demo user cannot do this. Sign in with the officer key."
    if request.method == "GET" or path.endswith("/validate"):
        return None
    length = request.headers.get("content-length", "")
    if request.method != "PATCH" and path.startswith("/services/specs") and not length.isdigit():
        return 411, "Content-Length required"
    if length.isdigit() and int(length) > DEMO_MAX_BODY:
        return 413, "This file is too large for a rule file."
    if len(_demo_hits) > 2000:
        _demo_hits.clear()
    visitor = request.headers.get("x-forwarded-for", "").split(",")[-1].strip() or (request.client.host if request.client else "?")
    hits, now = _demo_hits[visitor], time.monotonic()
    while hits and now - hits[0] > 60:
        hits.popleft()
    if len(hits) >= DEMO_WRITES_PER_MINUTE:
        return 429, "Too many changes in one minute. Please wait a little."
    hits.append(now)
    return None


def mcp_base() -> str:
    """http://mcp:8011/mcp -> http://mcp:8011"""
    return (os.getenv("KAAGAZ_MCP_URL") or "http://127.0.0.1:8011/mcp").rstrip("/").removesuffix("/mcp")


async def gate(request: Request, call_next):
    path = request.scope["path"].removeprefix(request.scope.get("root_path", ""))
    is_open = path in ("/studio/session", "/studio/demo") or (request.method == "GET" and path.startswith("/services"))
    if path.startswith(GUARDED) and not is_open and request.method != "OPTIONS":
        role = access.role(request)
        if role is None:
            return JSONResponse({"detail": "key required"}, status_code=401)
        if role == "demo" and (no := demo_refusal(request, path)):
            return JSONResponse({"detail": no[1]}, status_code=no[0])
        request.state.role = role
    response = await call_next(request)
    if (request.method in ("POST", "DELETE") and path.startswith("/services") and response.status_code < 300
            and not path.endswith("/validate")):
        nudge()
    return response


def nudge() -> None:
    """Tell the MCP server a spec changed; it also polls, so failure only costs a few seconds."""
    async def go():
        try:
            async with httpx.AsyncClient(timeout=10) as c:
                await c.post(f"{mcp_base()}/live/refresh", headers=access.headers())
        except httpx.HTTPError as e:
            log.info("MCP refresh nudge failed (%s); polling will pick it up", type(e).__name__)
    if os.getenv("KAAGAZ_MCP_URL"):
        task = asyncio.create_task(go())
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)


class Unlock(BaseModel):
    key: str


@router.get("/session")
def session(request: Request) -> dict:
    return {"locked": bool(access.key()), "ok": access.role(request) is not None,
            "role": access.role(request), "demo": access.demo_enabled(), "app_url": os.getenv("KAAGAZ_APP_URL") or ""}


@router.post("/session")
async def unlock(body: Unlock, request: Request, response: Response) -> dict:
    if access.key() and not access.matches(body.key):
        await asyncio.sleep(0.7)
        raise HTTPException(401, "wrong key")
    _sign_in(request, response, access.cookie_value(), days=7)
    return {"ok": True}


@router.post("/demo")
def demo_sign_in(request: Request, response: Response) -> dict:
    """One-click sign-in for judges: a limited cookie, no key involved."""
    if not access.demo_enabled():
        raise HTTPException(404, "demo sign-in is off")
    _sign_in(request, response, access.demo_cookie_value(), days=1)
    return {"ok": True, "role": "demo"}


def _sign_in(request: Request, response: Response, value: str, days: int) -> None:
    https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(access.COOKIE, value, httponly=True, samesite="strict", secure=https, max_age=days * 86400)


@router.get("/samples")
def samples() -> list[dict]:
    out = []
    for path in sorted(SAMPLES.glob("*.yaml")):
        text = path.read_text(encoding="utf-8")
        try:
            data = yaml.safe_load(text) or {}
        except yaml.YAMLError:
            data = {}
        out.append({"file": path.name, "id": data.get("id"), "name": data.get("name", path.stem),
                    "name_hi": data.get("name_hi", ""), "text": text})
    return out


class Reset(BaseModel):
    applications: bool = False  # also clear applications and analytics


@router.post("/reset")
async def reset(request: Request, body: Reset | None = None) -> dict:
    if body and body.applications and getattr(request.state, "role", "") == "demo":
        raise HTTPException(403, "The demo user cannot clear applications.")
    # Demo reset: only the seeded services remain, at version 1. Repeat the demo as often as you like.
    with db.connect() as c:
        removed = [r["id"] for r in c.execute("SELECT id FROM services")]
        c.execute("DELETE FROM services")
        c.execute("DELETE FROM service_versions")
        if body and body.applications:
            c.execute("DELETE FROM applications")
            c.execute("DELETE FROM precheck_events")
    seed()
    nudge()
    return {"reset": True, "before": removed}


# ---------- live MCP proxy ----------

async def _forward(method: str, path: str, content: bytes | None = None, timeout: float = 10) -> Response:
    try:
        async with httpx.AsyncClient(timeout=timeout) as c:
            r = await c.request(method, mcp_base() + path, content=content, headers=access.headers())
        return Response(r.content, status_code=r.status_code, media_type=r.headers.get("content-type"))
    except httpx.HTTPError as e:
        return JSONResponse({"detail": f"MCP server unreachable: {type(e).__name__}"}, status_code=502)


@router.get("/live/state")
async def live_state():
    return await _forward("GET", "/live/state")


@router.post("/live/call")
async def live_call(request: Request):
    body = await request.body()
    if getattr(request.state, "role", "") == "demo":
        try:
            name = json.loads(body).get("name")
        except (ValueError, AttributeError):
            name = None
        if name in DEMO_BLOCKED_TOOLS:
            raise HTTPException(403, "The demo user cannot run this tool: it uses paid AI credit.")
    return await _forward("POST", "/live/call", body, timeout=90)


@router.get("/live/events")
async def live_events(request: Request):
    last = request.headers.get("last-event-id")
    headers = access.headers() | ({"last-event-id": last} if last else {})
    client = httpx.AsyncClient(timeout=httpx.Timeout(None, connect=5))
    try:
        upstream = await client.send(client.build_request("GET", mcp_base() + "/live/events", headers=headers,
                                                          params=dict(request.query_params)), stream=True)
    except httpx.HTTPError as e:
        await client.aclose()
        return JSONResponse({"detail": f"MCP server unreachable: {type(e).__name__}"}, status_code=502)

    async def relay():
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        except httpx.HTTPError:
            pass
        finally:
            await upstream.aclose()
            await client.aclose()
    return StreamingResponse(relay(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
