# Changelog

All notable changes to Kaagaz, phase by phase. Format: Keep a Changelog (`Added / Changed / Fixed / Removed`).

## [Cloud Run] — 2026-11-30 IST
### Added
- `scripts/deploy_cloud_run.ps1`, `.gcloudignore`, Cloud Run section in `docs/DEPLOY.md` (live in Mumbai; checked end to end).
- One-click **demo user** in the Studio: a limited cookie, the officer key is never sent to the browser.
- `scripts/sample_runs.py`: sample runs on a local or deployed site, as the demo user.
### Tests
- 173 passing in Docker.

## [Documentation] — 2026-11-30 IST
### Added
- `DEMO_RUN_GUIDE.md`, finished `README.md` with screenshots, `docs/technical/` (8 documents), `docs/API_LIMITS.md`.
- `scripts/check_limits.py`: are the keys working, how much Groq allowance is left.
### Changed
- The image's default command is `serve.py` (Compose still sets one command per service).
### Verified
- The demo guide was run in Chrome with real file drags and manual photo uploads; `render.yaml` passes Render's schema.

## [Frontend, live voice, Studio, deployment] — 2026-11-30 IST
### Added
- Landing page (`web/`): WebGL silk hero, bilingual (Hindi first), live tool count, real SPECIMEN example.
- Voice assistant (`web/app/`): live conversation mode with an audio-reactive glow, live Hindi/English transcription
  while speaking, word-by-word captions while Kaagaz speaks, tap to interrupt, document checklist with camera upload
  and one-tap SPECIMEN papers, issue / application / status cards, "my application" panel.
- `/ws/stt`: relay to Sarvam realtime STT (saaras:v4, partial transcripts). Falls back to the browser's
  SpeechRecognition, then to recording + `/voice`.
- Studio (`govapi/static/console/`): Monaco editor, two-way flow canvas, inspector forms that edit the YAML and keep
  comments, live validation with line numbers, MCP event log, tool list and tester, versions, applications, insights.
- Repeatable live demo: drag or upload a rule file -> five tools, timed (about 0.15-0.4 s); four sample files in
  `specs/samples/` (one broken on purpose); "Upload all"; "Reset demo".
- MCP live view: `/live/state`, `/live/events` (SSE), `/live/call`, `/live/refresh`; govapi nudges the MCP server on
  publish (polling stays as backup) and proxies the view at `/studio/live/*`.
- `serve.py` (everything in one process, one port), `render.yaml`, `docs/DEPLOY.md`; optional officer key
  (`KAAGAZ_STUDIO_KEY`) and per-visitor rate limit (`KAAGAZ_RATE_LIMIT`).
### Changed
- Turns that follow from the rules alone (service named, answer given, photos sent, consent, status) skip the
  conversation model: 10-25 s -> about 0.2-3 s on the Groq free tier.
- Spec cache in the agent lives 3 s, so a republished rule file takes effect in running conversations.
### Fixed
- Text sat 0.16 em too high in every button (font metrics of Anek): corrected with `ascent-override` / `descent-override`.
- Seams in the voice glow and a heavy landing animation (lattice noise replaced, lower render resolution).
- The model once submitted an application when the citizen only asked for its status. Submitting now needs clear
  consent in that turn; `__submit` is refused on a status question whatever the model decides.
- A choice dropped by the extractor ("खेती और मज़दूरी") is recovered from the words for the question just asked.
### Tests
- 170 passing in Docker (30 new).

## [End-to-end live check] — 2026-11-30 IST
### Verified live (Docker, real LLM on Groq free tier, real Sarvam, real vision cache)
- UC1 happy path: question by question → photos read → "सब कागज़ सही हैं" → submitted (`UP-INC-2026-000005`,
  PDF) with fee ₹20, Tehsildar, 15 days from the spec.
- UC2 name mismatch: ration card "Ramesh K. Verma" vs ID "Ramesh Kumar Verma" caught; Hindi affidavit fix spoken.
- UC4 + UC9: widow pension published live → tools appear → "पहले आय प्रमाण पत्र" explanation → income certificate
  interview starts with the pension kept as the goal.
- UC8 out of scope: passport → honest "can't help yet", lists real services, suggests Tehsil / CSC.
- UC10 status: "submitted", then after the officer rejects, the officer's reason read out.
### Added
- Deterministic prerequisite chain: `set_service` on a service with a missing prerequisite switches to the
  prerequisite, keeps `goal_service`, returns the spec's explanation (`prerequisite` event); the explanation is
  always spoken first; after the prerequisite is submitted the reply mentions the goal.
- Forced answer capture (`capture_answers`): every citizen message during the interview goes through a small forced
  `save_answers` call (Gemini `tool_config` ANY / Groq `tool_choice`), also right after the service is chosen.
- Spoken outcomes from tools only (`outcome_phrase`): submission (number, fee, office, days, goal) and precheck (first
  fix, or "all papers match", or the missing question) — the model once invented a ₹100 fee.
- Interview turns ask the next required question from the spec (`next_step_phrase`), then the document checklist.
- `normalize_choices`: spoken choice answers mapped to spec options (खेती → agriculture, गाँव → rural).
- Status fallback (`status_phrase`) with the officer's reason; never asks questions after submission.
- Phone photos downscaled to a 1600 px upright JPEG before vision (EXIF rotation honoured).
- Static hosting: citizen app from `web/` at the agent's `/`, officer console from `govapi/static/console/` at
  `/console/`, both bind-mounted for live editing.
- `scripts/demo_chat.py`: live publish and officer-decision steps; scenarios for UC4, UC8, UC10.
### Fixed
- Replies are cut to the first question when the model asks several; date-format hints removed.
- `required_documents` widow-pension crash (previous entry) confirmed fixed live.
### Tests
- 140 passing in Docker.

## [Phase 6a — Speech backend] — 2026-11-30 IST
### Added
- `agent/voice.py`: Sarvam speech-to-text (`saaras:v4`, `mode=codemix`, 35 domain keyterms; any browser
  audio → ffmpeg → 16 kHz mono WAV; clips < 30 s) and text-to-speech (`bulbul:v4-flash`, voices
  `aparna_hi_kyc` / `simran_enhi_customer`; HTTP streaming MP3 with errors raised before the first byte, cached
  by sha256). Errors map to stable codes (`no_key`, `credits_exhausted`, `rate_limited`, `bad_audio`,
  `too_long`, `provider_error`, `network`).
- Agent endpoints: `POST /stt`, `POST /tts`, `GET /tts/{key}.mp3`, `POST /voice` (recording → transcript →
  reply in one call). `/chat` and `/voice` replies carry `audio_url` + `audio_cached`; `/session` returns a
  greeting with `greeting_audio_url`. Failures answer 503 `fallback: "browser"` (use Web Speech) or 400
  `fallback: "retry"`.
- `scripts/precache_demo.py`: renders every fixed sentence (greeting, fallbacks, all spec questions, document
  checklists, eligibility messages, the personas' Hindi fix texts) to `data/audio/` (committed: 48 files,
  4.3 MB, about Rs 7), so most demo audio plays instantly and offline.
- `docs/FRONTEND_API.md`: full contract for the citizen app and the officer console (endpoints, response
  shapes, UI events, voice fallback flow).
- `tests/test_voice.py` (fake Sarvam via `httpx.MockTransport`, real ffmpeg). 132 tests pass in Docker.
### Fixed
- `rules.services.required_documents` crashed for widow pension (`age_proof` lists an undeclared
  `birth_certificate`), so `widow_pension__required_documents` would have failed live; it also hid Aadhaar from
  the widow checklist because Aadhaar is also an age-proof alternative.
### Changed
- Fixed sentences (`GREETING`, `ALL_OK`, `NOT_HEARD`, `checklist_phrase`) live in `agent/core.py` so their
  cached audio always matches what the agent says.
### Verified live (Docker)
- STT: "मुझे आय प्रमाण पत्र बनवाना है बेटे की scholarship के लिए।" (codemix) in 0.8 s; TTS streamed in 0.8 s;
  cached prompts instant; a full voice turn (record → reply via tools) in 5 s.

## [Docker + live run] — 2026-11-29 IST
### Added
- `Dockerfile` (python:3.13-slim + libraqm + ffmpeg; build fails if Hindi shaping is unavailable),
  `docker-compose.yml` (govapi :8010 → mcp :8011 → agent :8012 on health checks; named volumes for the DB,
  uploads, caches, PDFs, sessions; `test` profile runs pytest; `tools` profile bind-mounts `./data` for
  maintenance scripts), `.dockerignore` (no `.env`, no local state in the image).
- `scripts/demo_chat.py`: plays a persona's side of the conversation against the running agent.
- `common/breaker.py`: a provider that fails with a billing/auth error is skipped for 10 minutes.
- Agent robustness for free-tier limits: slim tool schemas for session-filled tools (5.6K → 2.2K tokens),
  past turns keep only what was said, tools of other services hidden once a service is chosen, Groq model
  chain (`gpt-oss-120b` → `qwen3.8-27b` → `gpt-oss-20b`, separate budgets) with one rate-limit wait,
  answer keys mapped to the spec's keys (`father_name` → `father_or_husband_name`), `[STATE]` lists
  `question_keys` and `missing_required`, replies cleaned for speech (no markdown / lists / field names).
- Deterministic fallback reply when the LLM is unavailable: runs the precheck itself after uploads and speaks
  the first Hindi fix, or the checklist, or the next required question.
- Vision: Groq 429 retry with `retry-after`; demo extractions committed in `data/documents/extractions/`.
### Changed
- Vision prompt v2: states that the documents are fictional SPECIMENs (the model had refused to transcribe the
  identity card); `doc_type_detected` accepts `id_card` / `identity_card`.
- Accuracy scorer accepts Hindi-only printed fields read in Devanagari and the income-sources list form.
### Fixed
- Replay mode (`KAAGAZ_VISION_PROVIDERS=groundtruth`) no longer reads real cached extractions (tests are hermetic).
### Removed
- Local virtualenv workflow: Docker Compose is the only supported way to run Kaagaz.
### Results
- **Vision accuracy 99.5% (186/187 fields) on all 15 SPECIMEN images** with Groq `qwen/qwen3.8-27b`
  (target 90%); the miss is a Hindi-only address scored against its Latin ground truth.
- **UC2 live in Docker** (Groq free tier): service found, answers saved, ration-card name mismatch caught,
  Hindi affidavit fix spoken. 119 tests pass inside the `tests` container.

## [Phase 5 — Agent backend] — 2026-11-29 IST (live LLM run pending a working key)
### Added
- `agent/llm.py`: one interface over Gemini (function calling, `automatic_function_calling` off, thought
  parts replayed from `native`) and Groq (OpenAI-compatible tools), with `FallbackLLM`
  (`KAAGAZ_LLM_MODEL` → `KAAGAZ_LLM_FALLBACK_MODEL` → Groq) and `ScriptedLLM` for tests. MCP input schemas are
  cleaned for providers (`$ref` inlined, titles/defaults dropped).
- `agent/core.py`: the turn loop (≤ `KAAGAZ_MAX_TOOL_CALLS` tool calls, `KAAGAZ_TURN_TIMEOUT`, Hindi fallback
  reply, half-finished turns rolled back). Session-filled tool calls: `<svc>__precheck / __eligibility /
  __submit` get answers, documents and prerequisite refs from the session; `__questions` gets the answered
  keys. Local tools: `set_service`, `save_answers`, `correct_document_field`, `generate_application_pdf`. UI events:
  `checklist`, `document`, `issues`, `application`, `location`, `status`, `answers`, `pdf`, `error`.
- `agent/session.py`: server-side session (service, stage, answers, documents, last precheck, application,
  history), mirrored to `data/sessions/` (ignored); the model sees a compact masked `[STATE]` block each turn.
- `agent/prompts/system_hi.md`: Hindi caseworker prompt (one question at a time, tools-only facts, no
  promises, no ID numbers, honest out-of-scope answers).
- `agent/pdf.py`: bilingual application draft PDF drawn with Pillow + raqm (correct Devanagari shaping), filled
  from the spec's `form_fields`, marked as a Kaagaz draft, not an official form.
- `agent/main.py` (port 8012): `POST /session`, `GET /session/{id}`, `POST /chat` (text + `uploads`),
  `POST /upload` (starts reading in the background), `GET /pdf/{name}`, `GET /status/{app_id}`, `GET /health`.
- `vision/extract.py`: `KAAGAZ_VISION_PROVIDERS=groundtruth` replay of the demo images (tests / offline dev
  only; labelled, never cached).
- `tests/test_agent_flow.py`: UC1 and UC2 end to end by typing through the HTTP API against real govapi + MCP
  (scripted LLM), plus out-of-scope, LLM outage, upload validation and provider-format tests.
  `tests/servers.py` shared by the end-to-end tests. 115 tests passing.
### Fixed
- `govapi/seed.py`: an empty `GOVAPI_SEED_SPECS=` (as copied from `.env.example`) seeded nothing, so the MCP
  server had no services. Empty now means the default; `none` disables seeding.
- Masking no longer hides 10-digit mobile numbers (only 11–18 digit runs and 12-digit IDs).
### Notes for teammates
- The Gemini key in `.env` authenticates but its AI Studio project returns `402 prepayment credits depleted`.
  Use a key from a project without billing (free tier) or add `GROQ_API_KEY`.

## [Phase 4 — Vision] — 2026-11-29 IST (accuracy check pending a Gemini key)
### Added
- `vision/doctypes.py`: per-document extraction templates (identity card, ration card + member table, salary
  slip, self-declaration, death certificate, income certificate, bank passbook) using the **spec field names**,
  so an extraction goes straight into `<service>__precheck`; generic template for other spec documents.
- `vision/store.py`: content-addressed image store (`image_id` = sha256 prefix); demo images are indexed the
  same way, so a demo photo uploaded from a phone hits the committed cache. Rejects non-images and path tricks.
- `vision/extract.py`: `extract_document(image_id, doc_type)` — Gemini structured output (temperature 0,
  high media resolution, "copy exactly, keep initials" prompt) → fallback Gemini Flash-Lite → Groq (strict
  json_schema). Post-processing: dates → ISO (printed form kept), numbers parsed, IDs masked to last 4, every
  string scrubbed of 12-digit numbers, salary annual income derived from monthly, `low_confidence` (< 0.6),
  `doc_type_matches`. Cached by sha256(image, doc type, prompt version); demo images cache to
  `data/documents/extractions/` (committed), uploads to `data/cache/extract/` (ignored). Never raises: returns
  `vision_unavailable` with a Hindi message.
- `vision/compare.py`: `compare_documents` — deterministic name / address / DOB / income comparison across
  documents and spoken answers (match / minor_variant / mismatch + Hindi reason), applicant-on-ration-card check.
- MCP tools `extract_document` (uses the spec's field list when `service_id` is given) and `compare_documents`.
- `scripts/check_extraction_accuracy.py`: field-level accuracy vs `data/documents/index.json`; writes
  `data/documents/extractions/accuracy_report.json` and fills the demo cache.
- `tests/test_vision.py` (fake provider replays ground truth through the real pipeline). 108 tests passing.
### Fixed
- Name matching: one clearly different word is now always a mismatch ("Suresh Kumar Verma" vs "Ramesh Kumar
  Verma" scored ~89 and passed a threshold-85 check). New `rules.engine.names_conflict`, used by precheck and
  compare.

## [Phase 3 — Data] — 2026-11-29 IST
### Added
- `scripts/build_lgd_slice.py`: downloads the LGD daily mirror (content-hashed URLs read from the index,
  sha256-checked) and writes `data/lgd/up_lgd.json.gz` (1.1 MB, committed): 75 districts, 350 tehsils,
  105,353 inhabited villages (10,009 with a Hindi name, 105,314 with PIN codes), 770 urban local bodies.
- `data/lgd/aliases_hi.csv`: hand-written Hindi names + common/old names for all 75 UP districts
  (इलाहाबाद → Prayagraj, Noida → Gautam Buddha Nagar, Faizabad → Ayodhya...) and the tehsils of the
  persona districts (Lucknow, Bara Banki, Sitapur, Ghazipur, Varanasi).
- `common/location.py`: `resolve_location(text, district?, tehsil?, pincode?)` — Hindi / Hinglish / English
  → LGD district, tehsil and village codes. Exact alias match, then fuzzy on transliterated text, then a
  consonant skeleton (मोहनलालगंज ≈ Mohanlalganj). Villages are scored against the whole phrase the citizen
  said and are auto-picked only at ≥ 95; otherwise offered as choices (`needs_choice`). ~0.1 s per query.
- `common/pincode.py`: `validate_pincode(pin, district?)` — India Post PIN API (cached to
  `data/cache/pincode/`), offline fallback from LGD; checks the PIN belongs to the stated district.
- MCP tools `resolve_location` and `validate_pincode`; the LGD index preloads when the server starts.
- `tests/test_location.py` (offline) and smoke-test assertions for the new tools. 84 tests passing.
- `requirements-dev.txt` (`pyarrow`, only to rebuild the LGD slice).
### Notes for teammates
- SPECIMEN documents reviewed (contact sheet kept outside the repo): Devanagari conjuncts render
  correctly, watermark + fictional-data footer on every image, no emblems / "Aadhaar" wording.

## [Phase 2 — Dynamic MCP server] — 2026-11-29 IST
### Added
- `mcp_server/generator.py`: builds `<service>__questions | required_documents | eligibility | precheck |
  submit` from a RuleSpec, with input schemas derived from the spec (question keys → answer fields,
  document ids/fields → document fields). `questions` returns the next unanswered question(s);
  `submit` re-runs precheck and refuses while there are blocking errors.
- `mcp_server/watcher.py`: polls govapi for published specs every `KAAGAZ_POLL_SECONDS`, adds / replaces /
  removes tools, then sends `notifications/tools/list_changed` to both 2026-07-28 listen streams and
  handshake-era sessions (`SessionTracker`). Mounts the e-District pull tools (`edistrictup_*`) generated
  from govapi's OpenAPI. Reports each distinct precheck outcome (codes only) to govapi analytics.
- `mcp_server/server.py`: generic tools `list_services`, `resolve_prerequisites` (with `held_certificates`),
  `verify_certificate`, `get_application_status`; HTTP (`:8011/mcp`) and stdio transports.
- `tests/test_mcp_smoke.py`: starts govapi + MCP as subprocesses on spare ports with a temp DB and runs the
  whole flow through a real MCP client (mismatch → Hindi fix, submit, approve, verify, live publish →
  list_changed → new tools, prerequisites, unpublish → tools removed, analytics).
### Notes for teammates
- Start govapi first (`:8010`), then `python -m mcp_server`. If govapi is down, the MCP server keeps its
  current tools and retries.

## [Phase 1 — Rule spec + rules engine + gov platform core] — 2026-11-29 IST
### Added
- `common/spec.py`: Pydantic `RuleSpec` (questions, required docs with `one_of`, checks, eligibility,
  prerequisites, form fields). Accepts the master-plan aliases (`name_en`, `choices`, `refs`,
  `max_age_months`, `block`/`warn`) and validates required keys per check type.
- `common/text.py`: Devanagari→Latin transliteration (final-schwa deletion, initials like "के."),
  spelling folding, honorific removal, PIN extraction. `common/masking.py`: ID/account number masking.
- `rules/engine.py`: deterministic checks `name_match` (cross-script + initials), `address_match`
  (different PIN = error), `dob_match` (year-only = warning), `field_present`, `field_equals`,
  `doc_recency`, `value_range`; eligibility; prerequisites; issues sorted by priority.
- `rules/services.py`: `next_questions`, `required_documents`, `resolve_prerequisites` (cycle-safe).
- `specs/income_certificate.yaml`, `specs/widow_pension.yaml` (researched, with source URLs), `specs/SCHEMA.md`.
- `govapi/` (FastAPI + SQLite): spec registry with validate / versions / draft→publish→unpublish /
  YAML view; applications with status history, officer decisions and certificate issue on approval;
  analytics (top precheck failures with share %, officer rejections).
- Mocks on real contracts: API Setu e-District UP pull (spec-file and live path layouts, real error
  codes), SARAL/UMANG service list + `trackStatus` (real paths, assumed fields, labelled),
  NIC AI strict-name-match.
- `data/personas.json`, SPECIMEN document images + `data/documents/index.json`, Noto Sans Devanagari
  font, `scripts/generate_documents.py` (from the research prototype).
- Tests: 64 passing (`tests/test_rules_engine.py`, `tests/test_personas.py`, `tests/test_govapi.py`).
### Changed
- Specs: `extra_checks` merged into `checks` (the engine now supports every type).
- Mock certificate PDF/XML say "Kaagaz demo / not a government system" instead of a government name.
### Notes for teammates
- govapi runs on **port 8010** (8000 is taken by Docker Desktop on the dev machine).
- Seed: `income_certificate` published, `widow_pension` draft (publish it live in the demo).
  Reset: `python -m govapi.seed`.

## [Phase 0 — Setup] — 2026-11-29 IST
### Added
- Repository layout: `common/`, `rules/`, `specs/`, `govapi/` (+ `mocks/`, `static/console/`), `mcp_server/`,
  `agent/` (+ `prompts/`), `web/`, `data/` (`lgd/`, `documents/`, `cache/`), `scripts/`, `tests/`.
- `requirements.txt` with pinned versions (FastAPI, FastMCP 4.2.6, rapidfuzz, indic-transliteration,
  Pillow, reportlab, google-genai, sarvamai, pytest).
- `.env.example` listing every environment variable (names only).
- `.gitignore` entries for local DBs, caches, uploads and generated PDFs.
- Docs: `CHANGELOG.md`, `PROGRESS.md`, `DECISIONS.md`, `RUNBOOK.md`, `ARCHITECTURE.md`.
- README skeleton ("Built by voice with Wispr Flow").
### Notes for teammates
- Create the venv with `py -3.13 -m venv .venv` and `pip install -r requirements.txt` (see `RUNBOOK.md`).
