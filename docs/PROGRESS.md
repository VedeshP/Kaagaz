# Progress

Legend: ✅ done · 🚧 in progress · ⬜ not started · ✂️ cut

| Phase | Item | Status |
|---|---|---|
| 0 Setup | Repo layout, requirements, `.env.example`, docs, README skeleton | ✅ |
| 0 Setup | API keys in local `.env` (Sarvam, Gemini, optional Groq) | ⬜ (user) |
| 1 Rules + gov core | `common/spec.py` RuleSpec + `specs/SCHEMA.md` + 2 YAML specs | ✅ |
| 1 Rules + gov core | `rules/` checks (name/address/dob/field/recency/value/eligibility/prerequisite) | ✅ |
| 1 Rules + gov core | `govapi/` spec registry, applications, analytics | ✅ |
| 1 Rules + gov core | Mocks: e-District UP pull, SARAL status, strict-name-match | ✅ |
| 1 Rules + gov core | Unit + persona tests | ✅ |
| 2 Dynamic MCP | Generator, watcher, `tools/list_changed`, generic tools | ✅ |
| 2 Dynamic MCP | `resolve_location`, `validate_pincode` (needs Phase 3 data), `extract_document`, `compare_documents` (Phase 4), `generate_application_pdf` (Phase 5) | ⬜ |
| 3 Data | LGD UP slice, Hindi aliases, `resolve_location`, `validate_pincode` | ⬜ |
| 3 Data | Personas + SPECIMEN documents + `index.json` | 🚧 copied from prototype; human review of rendering pending |
| 4 Vision | `extract_document`, `compare_documents`, accuracy check, cache | ⬜ |
| 5 Agent | `/chat` loop, session state, Hindi prompt, `/upload`, PDF | ⬜ |
| 6 Voice + web | `/stt`, `/tts`, citizen web app | ⬜ |
| 7 Console | Services, rule editor, publish, applications, insights | ⬜ |
| 8 Demo | Precache, offline test, one-command run, README, video, deck | ⬜ |

## Known issues
- Persona names differ from the master plan text (plan: Sunil Yadav / Sunita Devi; data: Anil Kumar Yadav /
  Shanti Devi). Data wins; update pitch/demo script to match.
- SARAL mock field names are assumed (real paths only) — labelled `mock_shape: assumed`.
- ⚠️ Rule facts still to verify on official portals: income-certificate fee/SLA, widow-pension income limit.

## Next up
- Phase 3: LGD UP slice + Hindi aliases, `resolve_location`, `validate_pincode`; human review of SPECIMEN documents.
- Phase 4 can run in parallel: vision extraction + cache.
