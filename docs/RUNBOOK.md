# Runbook

Kaagaz runs **only with Docker Compose**: one command builds and starts everything, with no local Python
setup. All commands run from the repo root (`Kaagaz/`).

## 1. Prerequisites
- Docker Desktop (or Docker Engine) with Compose v2: `docker compose version`
- Chrome

## 2. Configure keys
```powershell
Copy-Item .env.example .env
```
Fill in what you have; an empty value means "use the default".

| Variable | Needed for | Where |
|---|---|---|
| `GEMINI_API_KEY` | agent LLM + vision (first choice) | https://aistudio.google.com — use a project **without billing** for the free tier; a billing project with no credit returns `402` |
| `GROQ_API_KEY` | agent LLM + vision (fallback, free) | https://console.groq.com |
| `SARVAM_API_KEY` | speech-to-text / text-to-speech | https://indus.sarvam.ai |

At least one of Gemini / Groq must work. `.env` is never copied into the image (`.dockerignore`); Compose passes
it to the containers at run time.

## 3. Start / stop
```powershell
docker compose up --build -d --wait
```
| Service | URL | What |
|---|---|---|
| `govapi` | http://127.0.0.1:8010/console/ (officer console) · /docs | government platform: rule registry, applications, analytics, mock government APIs |
| `mcp` | http://127.0.0.1:8011/mcp | dynamic MCP server (streamable HTTP) |
| `agent` | http://127.0.0.1:8012/ (citizen app from `web/`) · /docs | citizen-facing API: `/session`, `/chat`, `/voice`, `/stt`, `/tts`, `/upload`, `/pdf`, `/status` (contract: `docs/FRONTEND_API.md`) |

Services start in order (govapi → mcp → agent) on health checks. Inside Compose they reach each other at
`http://govapi:8010` and `http://mcp:8011/mcp`.
```powershell
docker compose ps
```
```powershell
docker compose logs -f agent
```
```powershell
docker compose down
```

### Runtime data (named volumes)
| Volume | Holds |
|---|---|
| `govapi-db` | SQLite: published specs, applications, analytics |
| `uploads` | citizen photos (shared by agent and mcp) |
| `cache` | extraction / TTS / PIN caches for uploads |
| `output` | generated application PDFs |
| `sessions` | conversation sessions |

Reset everything (fresh seed: income certificate published, widow pension draft):
```powershell
docker compose down -v
```

## 4. Try it
Live publish — within ~3 s the MCP server adds the `widow_pension__*` tools and sends `tools/list_changed`:
```powershell
curl.exe -X POST http://127.0.0.1:8010/services/widow_pension/publish
```
Rehearse a whole conversation by typing against the running agent (real LLM — read the replies):
```powershell
docker compose --profile tools run --rm tools python scripts/demo_chat.py p2_name_mismatch --agent http://agent:8012 --govapi http://govapi:8010
```
Scenarios: `p1_happy` (UC1 + officer rejection + status, UC10), `p2_name_mismatch` (UC2),
`p4_widow_no_income_cert` (live publish UC9 + prerequisite UC4), `out_of_scope` (UC8).
Or by hand: `POST /session`, then `POST /chat` with `{"session_id": "...", "text": "मुझे आय प्रमाण पत्र बनवाना है"}`.
Upload a photo with `POST /upload` (form fields `file`, `session_id`, `doc_type`) and pass
`{"image_id", "doc_type"}` in `uploads` of the next `/chat`.

Mock e-District pull (real API Setu contract) — save the body to `pull.json`:
```json
{"txnId": "f7f1469c-29b0-4325-9dfc-c567200a70f7", "format": "pdf",
 "certificateParameters": {"ApplicationNo": "UPINC2026000102", "CertificateID": "INCER5512340988"}}
```
```powershell
curl.exe -X POST http://127.0.0.1:8010/edistrictup/v3/incer/certificate -H "Content-Type: application/json" -H "X-APISETU-CLIENTID: kaagaz-demo-client" -H "X-APISETU-APIKEY: kaagaz-demo-key" --data-binary "@pull.json" -o cert.pdf
```
Without the two headers it returns `401 {"error":"invalid_authentication",...}`.

MCP over stdio (Claude Desktop / MCP Inspector):
```powershell
docker compose run --rm -i -T mcp python -m mcp_server --transport stdio
```

## 5. Tests
```powershell
docker compose --profile test run --rm tests
```
No API keys are used (the test service blanks them). Covers the rules engine, the 4 personas, govapi + mock
contracts, location, vision (fake model), the dynamic MCP server end to end, and the agent (UC1 + UC2 by typing
with a scripted model). About 1 minute.

## 6. Maintenance scripts (`tools` profile)
The `tools` container bind-mounts `./data` and `./scripts`, so results land in the repo.
- Vision accuracy on the 15 SPECIMEN images; also fills the committed demo cache `data/documents/extractions/`
  (add `--fresh` after changing the vision prompt):
  ```powershell
  docker compose --profile tools run --rm tools python scripts/check_extraction_accuracy.py
  ```
- Rebuild the UP location slice from the latest LGD mirror:
  ```powershell
  docker compose --profile tools run --rm tools python scripts/build_lgd_slice.py
  ```
- Pre-render the demo audio into `data/audio/` (committed; about Rs 7 of Sarvam credit; `--dry-run` first):
  ```powershell
  docker compose --profile tools run --rm tools python scripts/precache_demo.py
  ```
- Regenerate the SPECIMEN documents:
  ```powershell
  docker compose --profile tools run --rm tools python scripts/generate_documents.py
  ```

## 7. Configuration (optional, in `.env`)
| Variable | Default | Meaning |
|---|---|---|
| `KAAGAZ_LLM_MODEL` / `KAAGAZ_LLM_FALLBACK_MODEL` | `gemini-3.8-flash` / `gemini-3.5-flash-lite` | agent LLM (Gemini) |
| `KAAGAZ_GROQ_LLM_MODEL` | `openai/gpt-oss-120b,qwen/qwen3.8-27b,openai/gpt-oss-20b` | Groq models tried in order (separate free-tier budgets) |
| `KAAGAZ_VISION_MODEL` / `KAAGAZ_VISION_FALLBACK_MODEL` / `KAAGAZ_GROQ_VISION_MODEL` | `gemini-3.8-flash` / `gemini-3.5-flash-lite` / `qwen/qwen3.8-27b` | document reading |
| `KAAGAZ_MAX_TOOL_CALLS` / `KAAGAZ_TURN_TIMEOUT` | `8` / `45` | per-turn limits |
| `KAAGAZ_POLL_SECONDS` | `3` | how fast published specs become tools |
| `SARVAM_STT_MODEL` / `SARVAM_TTS_MODEL` | `saaras:v4` / `bulbul:v4-flash` | Sarvam models |
| `SARVAM_TTS_VOICE` / `SARVAM_TTS_VOICE_EN` | `aparna_hi_kyc` / `simran_enhi_customer` | voices (must belong to the TTS model) |
| `KAAGAZ_SPEC_SOURCES` / `KAAGAZ_SPECS_DIR` | `govapi` / `specs/` | where the MCP server reads specs from |
| `GOVAPI_SEED_SPECS` / `GOVAPI_SEED_DRAFTS` | income certificate / widow pension | specs loaded on first start (`none` = nothing) |
| `GOVAPI_CLIENT_ID` / `GOVAPI_API_KEY` | `kaagaz-demo-client` / `kaagaz-demo-key` | mock API Setu credentials |

A provider that fails with a billing/auth error (e.g. `402`) is skipped for 10 minutes; a rate limit (`429`) moves
to the next provider for that call. If every model is unavailable, the agent answers from the tools (precheck fix,
document checklist, or the next required question). Location data (`data/lgd/up_lgd.json.gz`) is committed and
works offline; PIN lookups fall back to it without internet.

## 8. Demo, limits, deployment
Demo: [DEMO_RUN_GUIDE.md](../DEMO_RUN_GUIDE.md). Limits: [API_LIMITS.md](API_LIMITS.md), and before an event:
```powershell
docker compose --profile tools run --rm tools python scripts/check_limits.py
```
Hosting: [DEPLOY.md](DEPLOY.md).
