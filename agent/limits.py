"""Per-visitor rate limit on the calls that cost AI credits (only matters on a public deployment).

KAAGAZ_RATE_LIMIT = requests per minute per visitor across /chat, /voice, /stt, /tts, /upload and /ws/stt
(0 or unset = off, the local default).
"""

from __future__ import annotations

import os
import time
from collections import defaultdict, deque

from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse

COSTLY = ("/chat", "/voice", "/stt", "/tts", "/upload", "/ws/stt")
MAX_VISITORS = 5000


def visitor(conn: HTTPConnection) -> str:
    # Render's proxy appends the connecting address, so the last entry cannot be forged by the client.
    forwarded = conn.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[-1].strip() or (conn.client.host if conn.client else "?")


class RateLimit:
    def __init__(self, app) -> None:
        self.app = app
        self.hits: dict[str, deque] = defaultdict(deque)

    async def __call__(self, scope, receive, send):
        limit = int(os.getenv("KAAGAZ_RATE_LIMIT") or 0)
        path = scope.get("path", "").removeprefix(scope.get("root_path", ""))
        if not limit or scope["type"] not in ("http", "websocket") or not path.startswith(COSTLY):
            return await self.app(scope, receive, send)
        now = time.monotonic()
        if len(self.hits) > MAX_VISITORS:
            self.hits.clear()
        q = self.hits[visitor(HTTPConnection(scope))]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) < limit:
            q.append(now)
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            await receive()
            return await send({"type": "websocket.close", "code": 1013})
        body = {"error": "rate_limited", "message": "Too many requests; wait a minute.", "fallback": "browser"}
        await JSONResponse(body, status_code=429, headers={"Retry-After": "30"})(scope, receive, send)
