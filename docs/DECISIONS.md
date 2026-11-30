# Decisions

Short ADR-style log. Newest at the bottom.

## 2026-11-29 — Python 3.13 virtualenv inside the repo (SUPERSEDED: Docker Compose only, see below)
- **Decision:** `py -3.13 -m venv .venv` in `Kaagaz/` (git-ignored).
- **Reason:** 3.13 is the default interpreter on the dev machine; every pinned library installs cleanly on it.
- **Rejected:** system Python (pollutes global packages), conda (extra tooling).

## 2026-11-29 — Pin to the versions verified in the research prototype
- **Decision:** `fastmcp==4.2.6` (pulls `mcp==2.3.0`, `httpx2`), `google-genai==3.6.1`, `sarvamai==0.1.50`,
  `rapidfuzz==3.14.6`, `indic-transliteration==2.3.83`.
- **Reason:** the prototype's dynamic-tool / `list_changed` behaviour was tested on exactly these, and FastMCP
  semantics change between versions. Pillow 13.0.0 here has libraqm (`features.check('raqm')` is True), so
  Devanagari conjuncts render correctly in SPECIMEN documents.
- **Rejected:** unpinned latest (risk of breaking hot reload before the deadline).

## 2026-11-29 — Rule specs in YAML, validated by Pydantic
- **Decision:** YAML authoring format; Pydantic `RuleSpec` validation; stored as JSON in SQLite.
- **Reason:** readable, supports comments and Hindi; the console generates it (master plan §2 #13).

## 2026-11-29 — Canonical spec field names follow the researched specs; plan names are aliases
- **Decision:** keep `name`, `docs`/`fields`/`field`, `options`, `max_age_days`, `error`/`warning` as canonical
  (the researched YAML specs use them) and accept the master plan §6 names as aliases.
- **Reason:** the researched specs are richer (initials handling, member matching, prerequisite blockers);
  aliases keep plan-style YAML from the console valid too.
- **Rejected:** rewriting both specs to the plan's shorter schema (loses features, risk of typos).

## 2026-11-29 — A transliteration match is a pass, not a warning
- **Decision:** names that match only after Devanagari→Latin transliteration pass (no issue). Initials-only
  differences stay a warning.
- **Reason:** in a voice app the spoken name arrives in Devanagari while ID cards are often Latin; flagging
  every such case would be a constant false alarm, which the plan's risk table asks to avoid.

## 2026-11-29 — Different PIN code is always an address error
- **Decision:** `address_match` raises an error when both addresses contain different 6-digit PINs, even if the
  spec marks the check as a warning.
- **Reason:** master plan §5.5 ("PIN differs → error"); text similarity alone can miss it.

## 2026-11-29 — Services have draft/published status
- **Decision:** uploads create versions; a new service starts as draft; `/services` returns published only
  (the MCP server polls it). Seed publishes income_certificate and drafts widow_pension.
- **Reason:** the live "publish" moment in the demo (UC9) needs an explicit state change.

## 2026-11-29 — govapi on port 8010
- **Decision:** default govapi port 8010.
- **Reason:** port 8000 is held by Docker Desktop (`com.docker.backend.exe`) on the dev machine.

## 2026-11-29 — e-District mock serves both path layouts
- **Decision:** `/edistrictup/v3/<doctype>/certificate` (published OpenAPI file, used for FastMCP import) and
  `/certificate/v3/edistrictup/<doctype>` (live API Setu server, incl. `/slcer`). Formats per doctype follow the
  spec exactly (xml only for `btcer`), plus the labelled `json` extension.

## 2026-11-29 — SARAL mock: real paths, assumed fields
- **Decision:** mirror the real UMANG/SARAL paths; use a UMANG-style envelope (`rs/rc/rd/pd`) with assumed
  field names, labelled `mock_shape: assumed` in every response.
- **Reason:** the operation schemas are not readable without a subscription.

## 2026-11-29 — MCP server on port 8011; location/vision/PDF tools land with their phases
- **Decision:** streamable HTTP on `127.0.0.1:8011/mcp` (next to govapi on 8010). `resolve_location` and
  `validate_pincode` are added in Phase 3 (they need the LGD slice and PIN cache), `extract_document` and
  `compare_documents` in Phase 4, `generate_application_pdf` in Phase 5.
- **Reason:** keep each tool backed by real data the moment it appears; no placeholder tools for the agent to misuse.

## 2026-11-29 — Analytics: one report per distinct precheck input
- **Decision:** the MCP server reports a precheck outcome to `/analytics/precheck-events` once per distinct
  (service, answers, documents) — codes, reasons and severities only, no values.
- **Reason:** agents may re-run the same precheck several times in a conversation; counting each would skew
  "where citizens get stuck". No PII leaves the session.

## 2026-11-29 — LGD slice as committed gzip JSON, loaded in memory (not SQLite)
- **Decision:** `data/lgd/up_lgd.json.gz` (1.1 MB) is committed; `common/location.py` loads it into memory
  (~3 s, preloaded in the background) and searches with rapidfuzz. The plan's `up_lgd.sqlite` + FTS is not used.
- **Reason:** works fully offline at the finale with no build step or download; only ~10% of UP villages have
  Hindi names, so matching is fuzzy over transliterated text anyway (FTS would not help); in-memory search is
  ~0.1 s per query.
- **Rejected:** building SQLite at startup (needs network or a committed binary DB).

## 2026-11-29 — Never auto-pick a village on a partial match
- **Decision:** village candidates are scored against everything the citizen said in that part of the address;
  a village is auto-selected only at ≥ 95, else returned as choices with `needs_choice: true`.
- **Reason:** persona villages are fictional (Saraiya Malik), and a real look-alike (Saraiya) must not silently
  replace what the citizen said. District and tehsil are still resolved, which is what the application needs.

## 2026-11-29 — India Post PIN API cached, LGD as offline fallback
- **Decision:** `validate_pincode` calls api.postalpincode.in (community API, no key) with a 4 s timeout and caches
  each answer; offline it uses LGD village PINs (UP only, `valid: null` outside UP).

## 2026-11-29 — Vision returns spec field names, not a generic schema
- **Decision:** each document template extracts exactly the fields the rule specs reference (`name`, `head_name`,
  `members`, `annual_income`, ...), each as `{value, confidence}`; values come back as a flat `fields` dict.
- **Reason:** the agent can pass an extraction straight to `<service>__precheck` with no mapping step, and the
  ground truth in `data/documents/index.json` uses the same names, so accuracy is measurable field by field.
- **Rejected:** the research sketch's generic `holder_name / father_or_spouse_name` schema (needs a mapping layer).

## 2026-11-29 — Every schema field is a string; empty means absent
- **Decision:** `value` is always a string ("" when not printed); numbers and dates are parsed in Python.
- **Reason:** nullable types are where Gemini's and Groq's JSON-schema subsets differ most; strings validate on
  both and parsing stays deterministic and testable.

## 2026-11-29 — Demo extractions are committed, upload extractions are not
- **Decision:** extractions of images in `data/documents/` are cached in `data/documents/extractions/` (committed);
  all other uploads in `data/cache/extract/` (git-ignored).
- **Reason:** zero vision calls on stage and identical output every run (finale Wi-Fi is unknown), without ever
  committing data from a real upload.

## 2026-11-29 — Names: one clearly different word is a mismatch
- **Decision:** besides the whole-string score, names with the same number of words are compared word by word;
  a word that is not equal, an initial, or a spelling variant (ratio ≥ 80) makes the pair a mismatch.
- **Reason:** "Suresh Kumar Verma" vs "Ramesh Kumar Verma" scores ~89 overall and slipped past a threshold-85
  check — exactly the kind of error Kaagaz exists to catch.

## 2026-11-29 — The server fills tool arguments from the session
- **Decision:** the agent keeps answers and document fields server-side; calls to `<svc>__precheck /
  __eligibility / __submit` are merged with session data (the model's args override), and `__questions` gets the
  answered keys. The model records information through a local `save_answers` tool.
- **Reason:** fewer tokens per turn, no chance of the model dropping or mistyping a field it already collected,
  and the deterministic checks always see everything the citizen gave.

## 2026-11-29 — Application PDF drawn with Pillow, not reportlab
- **Decision:** `agent/pdf.py` renders the page with Pillow (libraqm shaping) and saves it as PDF.
- **Reason:** reportlab does not shape Devanagari, so conjuncts (र्मा, क्ष, प्र) break. Trade-off: the PDF text is
  an image (not selectable) — acceptable for a printable draft.

## 2026-11-29 — Agent backend on port 8012; LLM order Gemini → Gemini Flash-Lite → Groq
- **Decision:** `uvicorn agent.main:app --port 8012`; providers tried in order per call (`FallbackLLM`).
- **Reason:** free tiers have per-project quotas; a second provider keeps a live demo alive.

## 2026-11-29 — Ground-truth replay for tests and offline dev
- **Decision:** `KAAGAZ_VISION_PROVIDERS=groundtruth` makes `extract_document` replay `data/documents/index.json`
  for the 15 demo images only, labelled `groundtruth-replay`, never cached.
- **Reason:** end-to-end tests run the MCP server as a separate process, where a test double cannot be injected;
  replay results must never be mistaken for (or committed as) real extractions.

## 2026-11-29 — Docker Compose is the only way to run Kaagaz
- **Decision:** one image (`Dockerfile`) for all Python services; `docker compose up --build -d --wait` starts
  govapi → mcp → agent; tests run with `docker compose --profile test run --rm tests`; maintenance scripts with the
  `tools` profile. The local venv was deleted.
- **Reason:** the team's requirement — easy, identical deployment on any machine (finale laptop, a server), no
  Python setup, system libraries (libraqm for Hindi, ffmpeg for audio) guaranteed. The image build fails if Hindi
  shaping is missing.
- **Rejected:** venv + per-service terminals (fragile, OS-dependent).

## 2026-11-29 — Free-tier LLM budget: slim context, model chain, deterministic fallback
- **Decision:** send the model slim schemas for session-filled tools, only what was said in past turns, and only
  the active service's tools; chain Groq models with separate budgets; when every model is unavailable, answer
  from the tools (precheck fix, checklist, next required question).
- **Reason:** Groq's free tier allows 8K tokens/min per model and Gemini's key has no credit; the citizen must
  never hit a dead end, and the facts come from deterministic tools anyway.

## 2026-11-29 — Vision prompt says the documents are fictional
- **Decision:** the system prompt states every demo document is a fictional SPECIMEN with masked numbers; the
  identity-card hint no longer mentions Aadhaar.
- **Reason:** `qwen3.8-27b` returned every identity-card field empty (a refusal); with the clarification it reads
  all 11 fields correctly. Overall accuracy went from 67.9% to 99.5%.

## 2026-11-30 — Speech: Sarvam REST for STT, HTTP streaming for TTS, browser as fallback
- **Decision:** push-to-talk clips go to Sarvam `saaras:v4` REST (`codemix`) after ffmpeg conversion to 16 kHz
  WAV; replies are spoken with `bulbul:v4-flash` HTTP streaming (MP3), cached by text. Any provider failure
  returns `fallback: "browser"`, and the web app switches to Web Speech (then typing / Wispr Flow).
- **Reason:** sub-second STT and first audio in tests; nothing to deploy; the streaming WebSocket needs raw PCM
  from an AudioWorklet (more moving parts than a demo needs).

## 2026-11-30 — Reply audio by id, fixed sentences pre-rendered
- **Decision:** every reply is registered under `tts_key(text)` and exposed as `audio_url: /tts/{key}.mp3`, so
  an `<audio>` element can play it directly. Fixed sentences live in code and are pre-rendered into `data/audio/`
  (committed).
- **Reason:** the browser needs a plain URL; the finale may have bad Wi-Fi, and the greeting, every spec question,
  the checklists and the persona fixes then play instantly with zero TTS calls.

## 2026-11-30 — Facts are spoken from tools; the model handles conversation
- **Decision:** after a submission or a precheck the reply is built from tool results (number, fee, office, days,
  fix texts); the next interview question comes from the spec; prerequisites switch services deterministically;
  every citizen message is passed through a forced `save_answers` extraction.
- **Reason:** live runs on small free models invented a ₹100 fee, dropped answers, asked several questions at once
  and skipped the prerequisite. Citizens act on what Kaagaz says, so facts and flow must not depend on the model.
  The model still handles free-form talk: greetings, explanations, follow-up questions, out-of-scope requests.
- **Bonus:** these sentences are stable, so their audio is pre-rendered and plays instantly.

## 2026-11-30 — Frontend served from the containers
- **Decision:** the citizen app lives in `web/` (served at the agent's `/`), the officer console in
  `govapi/static/console/` (served at govapi's `/console/`), both bind-mounted.
- **Reason:** same origin as the APIs (no CORS, relative URLs), microphone allowed on localhost, and still one
  `docker compose up` to run everything.

## 2026-11-30 — Frontend without a build step
- **Decision:** plain HTML/CSS/ES modules; Monaco, the `yaml` library and fonts are vendored (trimmed, licences kept).
- **Reason:** works offline on stage, bind-mounted live editing, no Node in the Docker image.

## 2026-11-30 — Consent and status are decided by rules, not the model
- **Decision:** submit only on an explicit "submit it", or a plain yes right after "shall I submit?"; a status question
  can never submit; service choice, next question, precheck and status replies skip the model.
- **Reason:** a small model submitted on "मेरा आवेदन कहाँ तक पहुँचा?". Also removes most of the rate-limit waiting.

## 2026-11-30 — One process for hosting, three services for development
- **Decision:** `serve.py` mounts the same three apps on one port; they still talk HTTP and MCP on localhost.
- **Reason:** one $7 Render instance instead of three; the dynamic MCP behaviour shown is the real one.
