# Progress

Legend: ✅ done · 🚧 in progress · ⬜ not started · ✂️ cut

| Phase | Item | Status |
|---|---|---|
| 0 Setup | Repo layout, requirements, `.env.example`, docs, README skeleton | ✅ |
| 0 Setup | API keys in local `.env` (Sarvam, Gemini, optional Groq) | ⬜ (user) |
| 1 Rules + gov core | `common/spec.py` RuleSpec + `specs/SCHEMA.md` + 2 YAML specs | ⬜ |
| 1 Rules + gov core | `rules/` checks (name/address/dob/field/recency/value/eligibility/prerequisite) | ⬜ |
| 1 Rules + gov core | `govapi/` spec registry, applications, analytics | ⬜ |
| 1 Rules + gov core | Mocks: e-District UP pull, SARAL status, strict-name-match | ⬜ |
| 1 Rules + gov core | Unit + persona tests | ⬜ |
| 2 Dynamic MCP | Generator, watcher, `tools/list_changed`, generic tools | ⬜ |
| 3 Data | LGD UP slice, Hindi aliases, `resolve_location`, `validate_pincode` | ⬜ |
| 3 Data | Personas + SPECIMEN documents + `index.json` | ⬜ |
| 4 Vision | `extract_document`, `compare_documents`, accuracy check, cache | ⬜ |
| 5 Agent | `/chat` loop, session state, Hindi prompt, `/upload`, PDF | ⬜ |
| 6 Voice + web | `/stt`, `/tts`, citizen web app | ⬜ |
| 7 Console | Services, rule editor, publish, applications, insights | ⬜ |
| 8 Demo | Precache, offline test, one-command run, README, video, deck | ⬜ |

## Known issues
- None yet.

## Next up
- Phase 1: rule spec model, rules engine, government platform core + mocks.
