# Progress

Legend: ✅ done · 🚧 in progress · ⬜ not started · ✂️ cut

| Phase | Item | Status |
|---|---|---|
| 0 Setup | Repo layout, requirements, `.env.example`, docs, README skeleton | ✅ |
| 0 Setup | Docker Compose as the only run path (build, run, tests, tools) | ✅ |
| 0 Setup | API keys in local `.env` | ✅ Groq + Sarvam; Gemini key has no credit (402) |
| 1 Rules + gov core | `common/spec.py` RuleSpec + `specs/SCHEMA.md` + 2 YAML specs | ✅ |
| 1 Rules + gov core | `rules/` checks (name/address/dob/field/recency/value/eligibility/prerequisite) | ✅ |
| 1 Rules + gov core | `govapi/` spec registry, applications, analytics | ✅ |
| 1 Rules + gov core | Mocks: e-District UP pull, SARAL status, strict-name-match | ✅ |
| 1 Rules + gov core | Unit + persona tests | ✅ |
| 2 Dynamic MCP | Generator, watcher, `tools/list_changed`, generic tools | ✅ |
| 2 Dynamic MCP | `resolve_location`, `validate_pincode` | ✅ |
| 2 Dynamic MCP | `extract_document`, `compare_documents` | ✅ |
| 2 Dynamic MCP | `generate_application_pdf` (agent-local tool; PDF needs session data) | ✅ |
| 3 Data | LGD UP slice, Hindi aliases, `resolve_location`, `validate_pincode` | ✅ |
| 3 Data | Personas + SPECIMEN documents + `index.json` | ✅ (agent-reviewed; human sign-off on contact sheet pending) |
| 4 Vision | `extract_document`, `compare_documents`, MCP tools, cache, offline tests | ✅ |
| 4 Vision | Live extraction + accuracy ≥ 90% on 15 images + committed demo cache | ✅ 99.5% (Groq) |
| 5 Agent | `/chat` loop, session state, Hindi prompt, `/upload`, PDF, UC1 + UC2 by typing (scripted LLM) | ✅ |
| 5 Agent | UC2 with a live LLM (Groq free tier, in Docker) | ✅ |
| 5 Agent | Conversation quality on a stronger model (free-tier Gemini key) | ⬜ |
| 6 Voice + web | `/stt`, `/tts`, citizen web app | ⬜ |
| 7 Console | Services, rule editor, publish, applications, insights | ⬜ |
| 8 Demo | Precache, offline test, one-command run, README, video, deck | ⬜ |

## Known issues
- Gemini key in `.env` returns `402 prepayment credits depleted`; everything runs on Groq's free tier,
  whose 8K tokens/min per model causes occasional rate-limited turns (handled by fallbacks). On Groq the
  model sometimes asks optional questions or numbers its options. A free-tier Gemini key should fix both.
- Persona names differ from the master plan text (plan: Sunil Yadav / Sunita Devi; data: Anil Kumar Yadav /
  Shanti Devi). Data wins; update pitch/demo script to match.
- SARAL mock field names are assumed (real paths only) — labelled `mock_shape: assumed`.
- Hindi names exist for all districts but only for the persona districts' tehsils; other tehsils match
  through transliteration (works for most, e.g. सिधौली/Sidhauli) — add aliases if a demo place fails.
- ⚠️ Rule facts still to verify on official portals: income-certificate fee/SLA, widow-pension income limit.

## Next up
- Phase 6: voice (`/stt` Sarvam + browser fallback, `/tts`) and the citizen web app. Needs `SARVAM_API_KEY`.
