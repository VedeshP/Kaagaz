# 2. Dynamic MCP server

Code: `mcp_server/generator.py`, `watcher.py`, `server.py`, `live.py`.

## From rule file to tools
`generator.build_tools(spec, ...)` creates five tools per service, named `<service_id>__<action>`:

| Tool | Input | Does |
|---|---|---|
| `__questions` | keys already answered, limit | next question(s), required first, in file order |
| `__required_documents` | none | papers, alternatives (`one_of`), fields to read |
| `__eligibility` | answers, documents | evaluates the eligibility rules |
| `__precheck` | answers, documents, prerequisite refs | every check; issues in priority order with Hindi/English fixes |
| `__submit` | the same, plus applicant name | runs precheck again and refuses on errors; then creates the application |

**The input schemas come from the file.** `answers_model` builds a Pydantic class with `create_model`: one field per
question, typed by the question (`integer`, `date`, `choice`...), with both languages in the description.
`documents_model` does the same for each paper and its fields, including `one_of` alternatives. Extra keys are allowed.
The functions are closures that fetch the *current* spec when called.

This is why the module does not use `from __future__ import annotations`: FastMCP must see real classes, not strings.

## Hot reload
`ServiceRegistry.refresh()`:
1. `GET /services` on govapi (published only).
2. Fingerprint each spec (SHA-256 of its JSON) and compare with what is registered.
3. Removed: drop five tools. New or changed: build five tools. Unchanged: nothing.
4. If anything changed, notify clients.

It runs when govapi calls `POST /live/refresh` after a publish (normally well under a second), and every 3 seconds as a
backup. A lock stops the two from overlapping. If govapi is down, current tools stay; an invalid spec is skipped alone.

## Telling the clients
FastMCP 4.2.6 does not send `tools/list_changed` by itself when tools change, so we do, on both protocol generations:
- 2026-07-28 clients: `mcp.notify_tools_changed()` reaches their listen streams.
- Older session-based clients: `SessionTracker` (a middleware) remembers their sessions and sends the notification on
  each one's standalone channel.

Our own agent lists the tools afresh for every model turn, so it needs no subscription.

## Fixed tools
`list_services`, `resolve_prerequisites`, `verify_certificate`, `get_application_status`, `resolve_location`,
`validate_pincode`, `extract_document`, `compare_documents`.

## Tools from OpenAPI
`mount_certificate_tools` reads govapi's OpenAPI and, with FastMCP's `OpenAPIProvider`, exposes only the e-District
routes as `edistrictup_<doctype>` (six tools). Adding a department API with an OpenAPI file needs no tool code.
Caller headers are never forwarded to the government API.

## Live view
`Bus` keeps the last 300 events and fans them out to subscribers. Routes on the MCP server:

| Route | Purpose |
|---|---|
| `GET /live/state` | tools with schemas, services, recent events, sequence number |
| `GET /live/events?after=N` | Server-Sent Events; `Last-Event-ID` resumes after a disconnect |
| `POST /live/call` | run a tool through an in-process MCP client (tool tester) |
| `POST /live/refresh` | rebuild now |

Events: `spec_detected`, `tool_registered`, `tool_removed`, `spec_removed`, `clients_notified`, `tool_called`. They hold
names and timings, never arguments or results, so no citizen data passes through.

## Connect another MCP client
- HTTP: `http://localhost:8011/mcp` (hosted: send the `X-Kaagaz-Key` header).
- stdio: `docker compose run --rm -i -T mcp python -m mcp_server --transport stdio`
