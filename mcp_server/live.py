"""Live view of the dynamic MCP server, for the Studio (officer console).

- `bus`: a small event log (spec detected, tool registered/removed, clients notified, tool called).
- HTTP routes on the MCP server: GET /live/state, GET /live/events (SSE), POST /live/refresh, POST /live/call.

Events never carry tool arguments or results, only names and timings, so no citizen data leaks here.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import deque

from fastmcp.server.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse

from common.access import key_ok

KEEP = 300
PING_SECONDS = 15


class Bus:
    def __init__(self) -> None:
        self.seq = 0
        self.log: deque[dict] = deque(maxlen=KEEP)
        self.subscribers: set[asyncio.Queue] = set()

    def emit(self, type_: str, **data) -> dict:
        self.seq += 1
        event = {"seq": self.seq, "at": round(time.time(), 3), "type": type_, **data}
        self.log.append(event)
        for q in list(self.subscribers):
            if q.full():
                self.subscribers.discard(q)  # a stuck browser tab; it reconnects and catches up
            else:
                q.put_nowait(event)
        return event

    def since(self, seq: int) -> list[dict]:
        return [e for e in self.log if e["seq"] > seq]


bus = Bus()


class CallLogger(Middleware):
    async def on_call_tool(self, context, call_next):
        started = time.perf_counter()
        name, ok = context.message.name, False
        try:
            result = await call_next(context)
            ok = not getattr(result, "is_error", False)
            return result
        finally:
            bus.emit("tool_called", tool=name, ok=ok, ms=round((time.perf_counter() - started) * 1000))


def _tool_json(t) -> dict:
    meta = t.meta or {}
    return {"name": t.name, "description": t.description or "", "input_schema": t.parameters,
            "service_id": meta.get("service_id")}


def _sse(e: dict) -> str:
    return f"id: {e['seq']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n"


def mount(mcp, registry) -> None:
    def denied(request: Request) -> JSONResponse | None:
        return None if key_ok(request) else JSONResponse({"detail": "key required"}, status_code=401)

    @mcp.custom_route("/live/health", methods=["GET"])
    async def live_health(_: Request):
        return JSONResponse({"ok": True, "services": len(registry.specs)})

    @mcp.custom_route("/live/state", methods=["GET"])
    async def live_state(request: Request):
        if (no := denied(request)) is not None:
            return no
        tools = sorted((_tool_json(t) for t in await mcp.list_tools()), key=lambda t: t["name"])
        services = [{"id": s.id, "name": s.name, "name_hi": s.name_hi, "version": s.version}
                    for s in registry.specs.values()]
        return JSONResponse({"seq": bus.seq, "tools": tools, "services": services,
                             "events": bus.since(bus.seq - 60)})

    @mcp.custom_route("/live/refresh", methods=["POST"])
    async def live_refresh(request: Request):
        """govapi calls this right after a publish/withdraw, so tools change at once (polling is the backup)."""
        if (no := denied(request)) is not None:
            return no
        return JSONResponse({"changes": await registry.refresh()})

    @mcp.custom_route("/live/call", methods=["POST"])
    async def live_call(request: Request):
        """Run one tool through a real MCP client session (the Studio's tool tester)."""
        if (no := denied(request)) is not None:
            return no
        from fastmcp import Client
        try:
            body = await request.json()
            name, args = body["name"], body.get("arguments") or {}
        except (ValueError, KeyError, TypeError, AttributeError):
            return JSONResponse({"detail": "expected {name, arguments}"}, status_code=400)
        started = time.perf_counter()
        try:
            async with Client(mcp) as client:
                result = await client.call_tool(name, args, raise_on_error=False)
        except Exception as e:  # noqa: BLE001 - shown to the officer testing the tool
            return JSONResponse({"ok": False, "ms": 0, "result": str(e)[:500]})
        data = result.structured_content
        if data is None or result.is_error:
            text = "".join(getattr(c, "text", "") for c in result.content or [])
            try:
                data = json.loads(text)
            except ValueError:
                data = text
        return JSONResponse({"ok": not result.is_error, "ms": round((time.perf_counter() - started) * 1000),
                             "result": data})

    @mcp.custom_route("/live/events", methods=["GET"])
    async def live_events(request: Request):
        if (no := denied(request)) is not None:
            return no
        last = request.headers.get("last-event-id") or request.query_params.get("after")
        after = int(last) if last and last.isdigit() else bus.seq
        if after > bus.seq:  # the server restarted; start over
            after = 0
        queue: asyncio.Queue = asyncio.Queue(maxsize=500)
        bus.subscribers.add(queue)

        async def stream():
            try:
                yield "retry: 1500\n\n"
                sent = after
                for e in bus.since(after):
                    sent = e["seq"]
                    yield _sse(e)
                while queue in bus.subscribers:
                    try:
                        e = await asyncio.wait_for(queue.get(), PING_SECONDS)
                    except TimeoutError:
                        yield ": ping\n\n"
                        continue
                    if e["seq"] > sent:
                        sent = e["seq"]
                        yield _sse(e)
            finally:
                bus.subscribers.discard(queue)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
