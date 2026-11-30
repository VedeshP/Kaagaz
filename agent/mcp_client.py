"""Thin MCP client: list the Kaagaz tools and call them (streamable HTTP)."""

from __future__ import annotations

import json
from typing import Any

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from common import access

from . import config

# Raw OpenAPI-generated tools duplicate verify_certificate; hide them from the conversation model.
HIDDEN_PREFIXES = ("edistrictup_",)


class MCP:
    def __init__(self, url: str | None = None) -> None:
        self.url = url or config.MCP_URL

    def _client(self) -> Client:
        return Client(StreamableHttpTransport(self.url, headers=access.headers()))

    async def list_tools(self) -> list[dict]:
        """Fresh list every turn: the server adds/removes service tools at runtime."""
        async with self._client() as client:
            tools = await client.list_tools()
        return [{"name": t.name, "description": t.description or "", "input_schema": t.input_schema or {}}
                for t in tools if not t.name.startswith(HIDDEN_PREFIXES)]

    async def call(self, name: str, args: dict) -> dict:
        async with self._client() as client:
            result = await client.call_tool(name, args, raise_on_error=False)
        if result.structured_content is not None:
            data: Any = result.structured_content
            # FastMCP wraps non-object returns as {"result": ...}
            if isinstance(data, dict) and set(data) == {"result"}:
                data = data["result"]
        else:
            text = "".join(getattr(c, "text", "") for c in result.content or [])
            try:
                data = json.loads(text)
            except ValueError:
                data = {"text": text}
        if result.is_error:
            return {"error": "tool_error", "message": str(data)[:500]}
        return data if isinstance(data, dict) else {"result": data}
