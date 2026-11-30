# 1. System overview

## Processes
One Docker image, three services (`docker-compose.yml`), each a Python 3.13 ASGI app:

| Service | Port | Code | Talks to |
|---|---|---|---|
| `govapi` | 8010 | `govapi/` | SQLite; the MCP server (nudge, live view) |
| `mcp` | 8011 | `mcp_server/`, `rules/`, `vision/` | govapi (HTTP); Gemini/Groq vision; India Post PIN API |
| `agent` | 8012 | `agent/`, serves `web/` | MCP (streamable HTTP); govapi (rule text); Sarvam; Gemini/Groq |

They start in order on health checks: govapi, mcp, agent. `serve.py` runs the same three apps in one process on one
port for hosting (`/`, `/gov`, `/mcp` and `/live`); they still call each other over HTTP and MCP on localhost.

## State
| Where | What | Volume |
|---|---|---|
| SQLite `govapi.db` | services, versions, applications, certificates, analytics | `govapi-db` |
| `data/sessions/*.json` | conversations (also in memory) | `sessions` |
| `data/uploads/` | photos, named by content hash | `uploads` |
| `data/cache/` | document readings, speech, PIN answers | `cache` |
| `data/output/` | application PDFs | `output` |
| MCP server memory | the current tools and the last 300 events | none, rebuilt from govapi |

The MCP server owns no data: restart it and it rebuilds every tool from govapi.

## One citizen turn
```mermaid
sequenceDiagram
  participant B as Browser
  participant A as Agent
  participant S as Sarvam
  participant L as Gemini/Groq
  participant M as MCP server
  participant G as govapi
  B->>A: WS /ws/stt, 16 kHz PCM
  A->>S: relay
  S-->>B: partial words (through A)
  S-->>B: final sentence
  B->>A: POST /chat
  A->>L: extract facts (forced tool call, small)
  A->>G: rule text (cached 3 s)
  A->>M: resolve_location, precheck... (only if needed)
  A-->>B: reply, events, audio_url
  B->>A: GET /tts/{key}.mp3
  A->>S: synthesise (only if not cached)
```

## One publish
```mermaid
sequenceDiagram
  participant U as Studio
  participant G as govapi
  participant M as MCP server
  participant C as MCP clients
  U->>G: POST /services/specs?publish=true
  G->>G: validate (Pydantic), store, version
  G-->>U: {id, version, status}
  G->>M: POST /live/refresh
  M->>G: GET /services
  M->>M: diff, build 5 tools
  M-->>U: SSE spec_detected, tool_registered x5
  M-->>C: notifications/tools/list_changed
```

## Dependencies
FastAPI and Pydantic v2, FastMCP 4.2.6, rapidfuzz, indic-transliteration, Pillow with libraqm, reportlab, ffmpeg,
websockets, httpx. Frontend: no framework and no build step.
