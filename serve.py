"""All of Kaagaz in one process on one port, for hosts that run a single container (Render).

    /            citizen site and app + agent API
    /gov/*       government platform (Studio at /gov/console/)
    /mcp, /live  dynamic MCP server

Same code as the three Compose services; they still talk to each other over HTTP and MCP (on localhost).
Run:  python serve.py     (PORT defaults to 8080)
"""

from __future__ import annotations

import logging
import os
import sys
from contextlib import asynccontextmanager

PORT = int(os.getenv("PORT") or 8080)
BASE = f"http://127.0.0.1:{PORT}"
# Set before the packages read their settings.
os.environ.update({"GOVAPI_URL": f"{BASE}/gov", "KAAGAZ_MCP_URL": f"{BASE}/mcp",
                   "KAAGAZ_STUDIO_URL": "/gov/console/", "KAAGAZ_APP_URL": "/"})

import uvicorn  # noqa: E402
from starlette.applications import Starlette  # noqa: E402
from starlette.requests import Request  # noqa: E402
from starlette.responses import JSONResponse  # noqa: E402
from starlette.routing import Mount  # noqa: E402

from agent.main import app as agent_app  # noqa: E402
from common import access  # noqa: E402
from govapi.main import app as gov_app  # noqa: E402
from mcp_server.server import mcp  # noqa: E402

mcp_app = mcp.http_app(path="/mcp", host_origin_protection=False)  # the key below protects it instead


async def mcp_entry(scope, receive, send):
    """Mounted at the root for /mcp and /live, so the MCP app keeps seeing its own full paths."""
    if scope["type"] == "http" and scope["path"].startswith("/mcp") and not access.key_ok(Request(scope)):
        return await JSONResponse({"detail": "key required"}, status_code=401)(scope, receive, send)
    await mcp_app(scope, receive, send)


@asynccontextmanager
async def lifespan(_):
    async with gov_app.router.lifespan_context(gov_app), mcp_app.lifespan(mcp_app), \
            agent_app.router.lifespan_context(agent_app):
        yield


site = Starlette(routes=[Mount("/gov", gov_app), Mount("/", agent_app)], lifespan=lifespan)


async def app(scope, receive, send):
    path = scope.get("path", "")
    if scope["type"] == "http" and (path in ("/mcp", "/mcp/") or path.startswith("/live/")):
        return await mcp_entry(scope, receive, send)
    await site(scope, receive, send)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpx2", "mcp", "fastmcp"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    uvicorn.run(app, host="0.0.0.0", port=PORT, access_log=False)
