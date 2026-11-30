# Architecture

One-page overview. In depth: [docs/technical/](technical/README.md).

```
                ┌─────────────────────────── CITIZEN ───────────────────────────┐
                │  Web app: 🎤 live voice  │ text box (Wispr Flow) │ 📷 upload  │
                └──────────────┬───────────────────────────────┬────────────────┘
                     audio     │                               │ images
                               ▼                               ▼
                    ┌──────────────────────── AGENT BACKEND (FastAPI) ─────────────────────┐
                    │ /stt → Sarvam saaras:v4      /upload → image store (id, sha256)       │
                    │ /chat → LLM (tool calling) ⇄ MCP client      /tts → Sarvam bulbul    │
                    │ session state: service, answers, docs, issues                         │
                    └──────────────────────────────┬────────────────────────────────────────┘
                                                   │ MCP (streamable HTTP)
                    ┌──────────────────────────────▼────────────────────────────────────────┐
                    │                    DYNAMIC MCP SERVER (FastMCP)                        │
                    │ generated per service: <svc>__questions / __required_documents /       │
                    │   __eligibility / __precheck / __submit                                 │
                    │ generic: list_services, resolve_prerequisites, get_application_status, │
                    │   verify_certificate, resolve_location, extract_document,               │
                    │   compare_documents, generate_application_pdf                           │
                    │ watcher: polls spec registry → add/remove tools → tools/list_changed   │
                    └───────┬──────────────────────┬───────────────────────┬────────────────┘
                            │                      │                       │
             ┌──────────────▼───────┐   ┌──────────▼──────────┐   ┌────────▼────────────────┐
             │ GOV PLATFORM (FastAPI)│   │ Gemini Flash vision │   │ LGD UP slice (gz JSON)  │
             │ spec registry + console│  │ (cached by sha256)  │   │ India Post PIN API      │
             │ applications, analytics│  └─────────────────────┘   └─────────────────────────┘
             │ MOCK gov APIs (real    │
             │ contracts): e-District │◄── officer console UI (rule editor, approvals, analytics)
             │ pull, SARAL status,    │
             │ strict-name-match      │
             └────────────────────────┘
```

## Components

| Folder | Component | Role |
|---|---|---|
| `web/` | Citizen web app | Landing page; assistant with live voice, text box (Wispr Flow dictation), document upload, results, PDF |
| `agent/` | Agent backend (:8012) | `/session` `/chat` `/voice` `/stt` `/tts` `/upload` `/pdf` `/status`; Sarvam STT/TTS with cache (`agent/voice.py`); LLM tool loop over MCP; server-side session fills tool arguments; local tools `set_service`, `save_answers`, `correct_document_field`, `generate_application_pdf` |
| `mcp_server/` | Dynamic MCP server | Rule specs → MCP tools at runtime; hot reload; `tools/list_changed` |
| `rules/` | Rules engine | Deterministic checks, eligibility, prerequisites |
| `vision/` | Vision | Image store, `extract_document` (Gemini → Groq, cached), deterministic `compare_documents` |
| `common/` | Shared | `RuleSpec` Pydantic models, masking, transliteration |
| `govapi/` | Government platform | Spec registry, applications, analytics, officer console, mock real-contract APIs |
| `specs/` | Rule specs | `income_certificate.yaml`, `widow_pension.yaml` |
| `data/` | Data | LGD UP slice, personas, SPECIMEN documents, demo caches |

## How "dynamic" works
Officer authors a spec → Pydantic validation → stored and versioned → publish → the MCP watcher sees the new
version → generates `<id>__questions|required_documents|eligibility|precheck|submit` → sends
`notifications/tools/list_changed` → the agent re-lists tools and serves the new service immediately.

## Publish to live tools
```
Studio --POST /services/specs?publish=true--> govapi --POST /live/refresh--> MCP server
Studio <--SSE /studio/live/events (proxied)-- govapi <--SSE /live/events---- |  builds 5 tools per spec
                                   MCP clients <--tools/list_changed---------+
```
## Live voice
```
microphone -> AudioWorklet (16 kHz PCM16) -> WS /ws/stt -> Sarvam realtime -> partials on screen
final text -> /chat -> rules fast path (or LLM) -> reply -> /tts/{key}.mp3 -> captions follow the audio
```
Single container (`serve.py`): agent at `/`, govapi at `/gov`, MCP at `/mcp` and `/live`, one process.
