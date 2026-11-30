"""Hot reload: keep the MCP tool list in sync with published specs and notify clients.

FastMCP 4.2.6 does not notify clients when tools are added or removed, so we do it:
- `mcp.notify_tools_changed()` reaches 2026-07-28-protocol clients holding a listen stream;
- `SessionTracker` reaches older, session-based clients on their standalone channel.
Either way, a fresh `tools/list` always shows the current tools.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from pathlib import Path

import httpx2
from fastmcp import FastMCP
from fastmcp.server.middleware import Middleware
from fastmcp.server.providers.openapi import MCPType, OpenAPIProvider, RouteMap
from mcp_types import ToolListChangedNotification
from mcp_types.version import MODERN_PROTOCOL_VERSIONS

from common import access
from common.spec import RuleSpec, load_specs_dir

from . import config, generator
from .live import bus

log = logging.getLogger("kaagaz.mcp")

DOCTYPES = ("incer", "ctcer", "dmcer", "btcer", "dtcer", "dpicr")


class SessionTracker(Middleware):
    """Remembers handshake-era sessions so background changes can notify them.

    In MCP SDK v2, ServerSession is a per-request proxy whose send_notification()
    (without related_request_id) uses the connection's standalone channel, so we keep
    the latest one per session id.
    """

    MAX_SESSIONS = 256

    def __init__(self) -> None:
        self.sessions: dict[str, object] = {}

    async def on_request(self, context, call_next):
        ctx = context.fastmcp_context
        if ctx is not None and ctx.request_context is not None:
            session = ctx.session
            if session.protocol_version not in MODERN_PROTOCOL_VERSIONS and ctx.session_id:
                self.sessions[ctx.session_id] = session
                while len(self.sessions) > self.MAX_SESSIONS:
                    self.sessions.pop(next(iter(self.sessions)))
        return await call_next(context)

    async def broadcast_tools_changed(self) -> int:
        sent = 0
        for sid, session in list(self.sessions.items()):
            try:
                await session.send_notification(ToolListChangedNotification())
                sent += 1
            except Exception:  # client went away
                self.sessions.pop(sid, None)
        return sent


class ServiceRegistry:
    """Current published specs, and the tools registered for each."""

    def __init__(self, mcp: FastMCP, sessions: SessionTracker, http: httpx2.AsyncClient,
                 sources: set[str] | None = None, specs_dir: Path | None = None) -> None:
        self.mcp, self.sessions, self.http = mcp, sessions, http
        self.sources = sources or config.SPEC_SOURCES
        self.specs_dir = specs_dir or config.SPECS_DIR
        self.specs: dict[str, RuleSpec] = {}
        self.fingerprints: dict[str, str] = {}
        self.reported: set[str] = set()
        self.certificates_mounted = False
        self.last_changes: list[str] = []
        self._lock = asyncio.Lock()

    def get(self, service_id: str) -> RuleSpec:
        if service_id not in self.specs:
            raise ValueError(f"Unknown service '{service_id}'. Call list_services to see what is available.")
        return self.specs[service_id]

    # ----- spec loading -----

    async def fetch_specs(self) -> dict[str, RuleSpec] | None:
        """Merge spec sources (govapi wins over dir). None if govapi is unreachable."""
        specs: dict[str, RuleSpec] = {}
        if "dir" in self.sources and self.specs_dir.is_dir():
            specs |= load_specs_dir(self.specs_dir)
        if "govapi" in self.sources:
            try:
                resp = await self.http.get("/services", params={"status": "published"})
                resp.raise_for_status()
            except httpx2.HTTPError as e:
                log.warning("govapi unreachable (%s); keeping current tools", e)
                return None
            for item in resp.json():
                try:
                    specs[item["id"]] = RuleSpec.model_validate(item["spec"])
                except ValueError as e:
                    log.error("skipping invalid spec %s: %s", item.get("id"), e)
        return specs

    def apply(self, specs: dict[str, RuleSpec]) -> list[str]:
        """Register / replace / remove tools so they match `specs`. Returns change lines."""
        changes = []
        for sid in set(self.specs) - set(specs):
            bus.emit("spec_removed", service_id=sid)
            self._remove_tools(sid)
            del self.specs[sid], self.fingerprints[sid]
            changes.append(f"removed {sid}")
        for sid, spec in specs.items():
            fp = hashlib.sha256(spec.model_dump_json().encode()).hexdigest()
            if self.fingerprints.get(sid) == fp:
                continue
            is_new = sid not in self.specs
            bus.emit("spec_detected", service_id=sid, version=spec.version, is_new=is_new, name=spec.name,
                     questions=len(spec.questions), docs=len(spec.required_docs), checks=len(spec.checks),
                     rules=len(spec.eligibility))
            if not is_new:
                self._remove_tools(sid)
            self.specs[sid], self.fingerprints[sid] = spec, fp
            for tool in generator.build_tools(spec, self.get, self.submit, self.report):
                self.mcp.add_tool(tool)
                bus.emit("tool_registered", tool=tool.name, service_id=sid)
            changes.append(f"{'added' if is_new else 'updated'} {sid} v{spec.version}")
        return changes

    def _remove_tools(self, sid: str) -> None:
        for name in generator.tool_names(sid):
            try:
                self.mcp.local_provider.remove_tool(name)
                bus.emit("tool_removed", tool=name, service_id=sid)
            except Exception:  # already gone
                pass

    async def refresh(self) -> list[str]:
        async with self._lock:  # a publish nudge and the poll loop may overlap
            return await self._refresh()

    async def _refresh(self) -> list[str]:
        changes = []
        specs = await self.fetch_specs()
        if specs is not None:
            changes = self.apply(specs)
        if not self.certificates_mounted and await self.mount_certificate_tools():
            changes.append("mounted e-District certificate tools")
        if changes:
            self.last_changes = changes
            log.info("tools changed: %s", "; ".join(changes))
            await self.mcp.notify_tools_changed()  # 2026-07-28 listen streams
            sent = await self.sessions.broadcast_tools_changed()  # handshake-era sessions
            bus.emit("clients_notified", sessions=sent, changes=changes)
        return changes

    async def poll_forever(self) -> None:
        while True:
            await asyncio.sleep(config.POLL_SECONDS)
            try:
                await self.refresh()
            except Exception:
                log.exception("refresh failed")

    # ----- govapi calls -----

    async def submit(self, packet: dict) -> dict:
        resp = await self.http.post("/applications", json=packet, headers=access.headers())
        resp.raise_for_status()
        return resp.json()

    async def report(self, service_id: str, inputs: dict, result: dict) -> None:
        """Send one anonymised precheck outcome (codes and reasons only) per distinct input."""
        key = hashlib.sha256(json.dumps([service_id, inputs], sort_keys=True, default=str).encode()).hexdigest()
        if key in self.reported:
            return
        self.reported.add(key)
        issues = [{"code": i["code"], "reason": i["reason"], "severity": i["severity"]} for i in result["issues"]]
        try:
            await self.http.post("/analytics/precheck-events",
                                 json={"service_id": service_id, "issues": issues, "session": key[:16]},
                                 headers=access.headers())
        except httpx2.HTTPError as e:
            log.warning("could not report analytics: %s", e)

    async def mount_certificate_tools(self) -> bool:
        """Generate tools from govapi's OpenAPI, keeping only the real API Setu routes.

        Adding a department API = adding its OpenAPI routes; no hand-written tool code.
        """
        try:
            resp = await self.http.get("/openapi.json")
            resp.raise_for_status()
        except httpx2.HTTPError:
            return False
        provider = OpenAPIProvider(
            resp.json(),
            client=httpx2.AsyncClient(base_url=config.GOVAPI_URL, headers=config.APISETU_HEADERS, timeout=30),
            route_maps=[RouteMap(pattern=r"^/edistrictup/v3/", mcp_type=MCPType.TOOL),
                        RouteMap(mcp_type=MCPType.EXCLUDE)],
            mcp_names={d: f"edistrictup_{d}" for d in DOCTYPES},  # FastMCP rewrites "__"
            mcp_component_fn=_text_formats_only,
            tags={"edistrict", "api-setu-contract"},
            validate_output=False,
            forward_client_headers=False,  # never pass the caller's headers to the government API
        )
        self.mcp.add_provider(provider)
        self.certificates_mounted = True
        return True


def _text_formats_only(route, component) -> None:
    """OpenAPI tools can't return binary bodies, so hide format=pdf from the MCP schema.

    The HTTP API itself still serves PDFs (the real API Setu behaviour).
    """
    fmt = component.parameters.get("properties", {}).get("format")
    if fmt and "enum" in fmt:
        fmt["enum"] = [f for f in fmt["enum"] if f != "pdf"]
        fmt["description"] = "Response format. Use 'json' (PDF is available over HTTP, not via MCP)."
        fmt["default"] = "json"
    component.description = f"{component.description} Real API Setu contract (POST {route.path})."
