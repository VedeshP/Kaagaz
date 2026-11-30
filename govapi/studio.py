"""Everything the Studio (officer console) needs besides the registry itself.

- access gate (only when KAAGAZ_STUDIO_KEY is set) and the unlock endpoint
- /studio/live/*: same-origin proxy to the MCP server's live view
- /studio/samples: demo rule files to upload; /studio/reset: back to the starting state
"""

from __future__ import annotations

import asyncio
import logging
import os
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


def mcp_base() -> str:
    """http://mcp:8011/mcp -> http://mcp:8011"""
    return (os.getenv("KAAGAZ_MCP_URL") or "http://127.0.0.1:8011/mcp").rstrip("/").removesuffix("/mcp")


async def gate(request: Request, call_next):
    path = request.scope["path"].removeprefix(request.scope.get("root_path", ""))
    is_open = path == "/studio/session" or (request.method == "GET" and path.startswith("/services"))
    if path.startswith(GUARDED) and not is_open and request.method != "OPTIONS" and not access.key_ok(request):
        return JSONResponse({"detail": "key required"}, status_code=401)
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
    return {"locked": bool(access.key()), "ok": access.key_ok(request), "app_url": os.getenv("KAAGAZ_APP_URL") or ""}


@router.post("/session")
async def unlock(body: Unlock, request: Request, response: Response) -> dict:
    if access.key() and not access.matches(body.key):
        await asyncio.sleep(0.7)
        raise HTTPException(401, "wrong key")
    https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(access.COOKIE, access.cookie_value(), httponly=True, samesite="strict", secure=https,
                        max_age=7 * 86400)
    return {"ok": True}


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
async def reset(body: Reset | None = None) -> dict:
    """Demo reset: only the seeded services remain, at version 1. Repeat the demo as often as you like."""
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
    return await _forward("POST", "/live/call", await request.body(), timeout=90)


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
