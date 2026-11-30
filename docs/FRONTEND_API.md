# Frontend API contract

Everything the citizen web app and the officer console need. The backend is complete: start it with
`docker compose up --build -d --wait`. CORS is open, so a page served from anywhere (or a Vite dev server)
can call it. Interactive docs: http://127.0.0.1:8012/docs (agent) and http://127.0.0.1:8010/docs (govapi).

| Base URL | Used by |
|---|---|
| `http://127.0.0.1:8012` (agent) | citizen web app |
| `http://127.0.0.1:8010` (govapi) | officer console |

---

## 0. Where the frontend files go
| App | Folder | Served at | Notes |
|---|---|---|---|
| Citizen app | `web/` (`index.html` + assets) | http://127.0.0.1:8012/ | same origin as the API: use relative URLs (`/voice`, `/chat`), no CORS, and the microphone works on localhost |
| Officer console | `govapi/static/console/` | http://127.0.0.1:8010/console/ | same origin as the govapi API |

Both folders are bind-mounted into the containers: edit and reload, no rebuild. With a bundler (Vite etc.) build into
these folders, or run its dev server against the APIs (CORS is open). The microphone needs **https or localhost**: on a
phone, open the app through an https tunnel or serve it with TLS.

What the reply text is: during the interview the next question comes from the spec, and after a precheck or a
submission the reply is built from the tool results (fix text, application number, fee, office, days), so what you
show and play is always backed by data. Pre-rendered audio covers all of these sentences.

## 1. Citizen app (agent :8012)

### 1.1 Start a conversation
`POST /session` `{"lang": "hi"}` (`"hi"` or `"en"`)
```json
{"session_id": "s9eCdc84PRsQ",
 "greeting": "नमस्ते! मैं कागज़ हूँ। बोलिए, आपको कौन सा सरकारी काम करवाना है?",
 "greeting_audio_url": "/tts/1a2b...32hex.mp3",
 "session": { ...see 1.6... }}
```
Show the greeting and play `greeting_audio_url` (pre-rendered, instant).

### 1.2 Talk: voice (recommended) or text
**Voice, one call:** `POST /voice` (multipart): `audio` (the MediaRecorder blob, WebM/Opus or MP4, < 30 s),
`session_id`, optional `lang`. Returns the same body as `/chat` plus `transcript`:
```json
{"transcript": {"text": "मुझे आय प्रमाण पत्र बनवाना है बेटे की scholarship के लिए।", "language_code": "hi-IN",
                "audio_seconds": 3.4, "seconds": 0.77, "provider": "sarvam:saaras:v4"},
 "reply": "आपका पूरा नाम क्या है? ...", "audio_url": "/tts/....mp3", ...}
```
**Text:** `POST /chat` `{"session_id": "...", "text": "...", "lang": "hi"}`. Wispr Flow dictation goes into the
text box and is sent here.

**Chat response** (both):
```json
{"reply": "plain sentences to show AND speak (no markdown)",
 "audio_url": "/tts/<32 hex>.mp3",      // play it: <audio src=BASE+audio_url>
 "audio_cached": true,                  // true = instant (pre-rendered); false = streamed from Sarvam
 "events": [ ...see 1.5... ],
 "session": { ...see 1.6... },
 "model": "groq:openai/gpt-oss-120b",   // "fallback:tools" when the LLM was unavailable
 "tool_calls": [{"name": "list_services", "ok": true}],
 "seconds": 5.0}
```

### 1.3 Documents
1. `POST /upload` (multipart): `file` (JPEG/PNG/WEBP/HEIC, ≤ 15 MB), `session_id`, `doc_type`. Reading starts
   immediately in the background.
   ```json
   {"image_id": "93fd0a1b2c3d4e5f", "mime": "image/jpeg", "size": 312345, "doc_type": "aadhaar", "status": "reading"}
   ```
2. Then `POST /chat` with `"uploads": [{"image_id": "...", "doc_type": "aadhaar"}, ...]` (text may be `""`).
   Send all photos of one step in one `/chat` so the precheck runs once.

`doc_type` values come from the `checklist` event (`documents[].id`, or for a `one_of` item the chosen
alternative's id, e.g. `salary_slip` or `self_declaration` for `income_proof`). For the income certificate:
`aadhaar`, `ration_card`, `salary_slip` / `self_declaration`.

### 1.4 Speech helpers and fallbacks
| Call | Body | Returns |
|---|---|---|
| `POST /stt` | multipart `audio`, `lang` | `{"text", "language_code", "audio_seconds", "seconds", "provider"}` |
| `POST /tts` | `{"text", "lang"}` | `audio/mpeg` (header `X-Kaagaz-Audio: cached` or `sarvam`) |
| `GET /tts/{key}.mp3` | — | `audio/mpeg`; usable directly as `<audio src>` |

Errors from `/voice`, `/stt`, `/tts`:
```json
{"error": "credits_exhausted", "message": "...", "fallback": "browser"}   // HTTP 503
{"error": "bad_audio" | "too_long" | "no_speech", "message": "...", "fallback": "retry"}  // HTTP 400
```
- `fallback: "browser"` (503: no key, credits used up, rate limit, network): switch to the browser for the
  rest of the session. Speech-to-text: `webkitSpeechRecognition` with `lang = "hi-IN"`, then send the text to
  `/chat`. Speech: `speechSynthesis` with a `hi-IN` voice ("Google हिन्दी" in Chrome). If neither exists, focus
  the text box (typing or Wispr Flow).
- `fallback: "retry"` (400): ask the citizen to speak again. `no_speech` also carries an `audio_url` that says so.
- If an `<audio>` element fires `error`, speak the `reply` text with `speechSynthesis`.

Push-to-talk tips: `MediaRecorder` with `audio/webm;codecs=opus` (Chrome) or `audio/mp4` (Safari); auto-stop at
25 s; `getUserMedia({audio: {echoCancellation: true, noiseSuppression: true}})`; needs https or localhost.

```js
async function sendVoice(blob) {
  const fd = new FormData();
  fd.append("audio", blob, "clip.webm"); fd.append("session_id", sessionId);
  const r = await fetch(`${AGENT}/voice`, {method: "POST", body: fd});
  const body = await r.json();
  if (r.ok) return render(body);                       // shows reply + events, plays body.audio_url
  if (body.fallback === "browser") return browserListen();   // then POST /chat with the text
  if (body.audio_url) play(body.audio_url);            // "say it again"
}
```

### 1.5 Events (render these as UI)
Each `/chat` / `/voice` response has `events: [...]`, in the order they happened:

| `type` | Payload | Suggested UI |
|---|---|---|
| `answers` | `answers: {key: value}` | update the "what I have noted" summary |
| `prerequisite` | `goal_service` (e.g. `widow_pension`), `first` (e.g. `income_certificate`), `message_hi`, `message_en` | banner: "first the income certificate, then the pension"; `session.goal_service` stays set until the goal is resumed |
| `location` | `location: {district, subdistrict, village, village_candidates[], needs_choice}`; each place has `name_en`, `name_hi`, `code` | show the resolved place; if `needs_choice`, show the candidates as buttons |
| `checklist` | `service_id`, `documents: [{id, name_hi, name_en, fields, optional, have, one_of?: [{id, name_hi, name_en}]}]` | document checklist with ✅ / ⬜ and an upload button per item (`one_of` → let the citizen pick which one) |
| `document` | `doc_id`, `document: {image_id, fields, confidence, low_confidence[], doc_type_matches, is_specimen, missing[]}` | "what I read" card; highlight `low_confidence` fields for confirmation; if `doc_type_matches === false`, warn |
| `issues` | `service_id`, `ok`, `issues: [{code, reason, severity: "error"\|"warning", message_en, fix_hi, fix_en, details}]` | red (error) / amber (warning) cards with `fix_hi`, each with a 🔊 button (`POST /tts`); `ok: true` + empty list → green "all papers match" |
| `application` | `application: {id, status, status_hi, service_id}`, `next_steps: {authority, fee_inr, sla_days}`, `pdf_url`, `goal_service` (set when this was a prerequisite) | success screen: application number, fee, office, expected days, "Download PDF" (`BASE + pdf_url`) |
| `pdf` | `url` | PDF link |
| `status` | `status: {id, status, status_hi, reason, history[], certificate}` | status timeline; show officer `reason` on rejection |
| `error` | `message` | non-blocking notice (the reply is still valid) |

Issue codes: `name_mismatch`, `address_mismatch`, `dob_mismatch`, `field_mismatch`, `stale_document`,
`unreadable_date`, `value_out_of_range`, `missing_prerequisite`, `not_eligible`, `missing_document`,
`missing_field`, `missing_answer`.

### 1.6 Session object (`session` in responses, `GET /session/{id}`)
```json
{"id": "...", "lang": "hi", "service_id": "income_certificate", "goal_service": null,
 "stage": "start | collecting_answers | collecting_documents | prechecking | ready | submitted",
 "answers": {"applicant_name": "...", "annual_income": 138000},
 "documents": {"aadhaar": {"image_id": "...", "fields": {...}, "low_confidence": []}},
 "last_precheck": {...}, "application": {"id": "UP-INC-2026-000001", ...} | null, "pdf_url": "/pdf/..." | null}
```
Use `stage` to pick the screen (home → conversation → documents → issues → ready → submitted).

### 1.7 Other
- `GET /pdf/{name}`: the application PDF (bilingual draft).
- `GET /status/{application_id}`: application status (also reachable by asking "मेरा आवेदन कहाँ तक पहुँचा?").
- `GET /health`: `{"ok", "llm", "mcp", "voice": {"sarvam_key", ...}}`; show a banner if `voice.sarvam_key` is false.

---

### 1.8 Live transcription and site helpers
- `WS /ws/stt?lang=hi|en`: send 16 kHz mono PCM16 binary frames (about 100 ms each); `{"type":"stop"}` to finish.
  Receive `ready`, `speech_start`, `partial {text}`, `speech_end`, `final {text}`, `done`, or
  `error {error, fallback:"browser"}`. A partial replaces the previous one; send the `final` text to `/chat`.
- `GET /live-services`: `{tool_count, services:[{id,name_en,name_hi,version}]}` right now.
- `GET /specimens`: fictional people and their SPECIMEN images. `GET /app-config`: `{studio_url, voice}`.

---

## 2. Officer console (govapi :8010)

| Page | Calls |
|---|---|
| Services | `GET /services?status=all` → `[{id, name, name_hi, authority, status: "draft"\|"published", version, updated_at, published_at, spec}]`; `POST /services/{id}/publish`, `POST /services/{id}/unpublish`; `GET /services/{id}/versions` |
| Rule editor | `GET /services/{id}/yaml` (text); `POST /services/specs/validate` with the YAML as the raw body → `{valid, id, errors: [{loc: ["checks","0","docs"], msg, type}], spec}`; save with `POST /services/specs` (raw YAML or JSON body; `?publish=true` to go live) → `{id, version, status, result: "created"\|"updated"\|"unchanged"}`; invalid → 422 `{"detail": {"message", "errors": [...]}}`. Field reference: `specs/SCHEMA.md` |
| Applications | `GET /applications?status=&service_id=` → `[{id, service_id, applicant_name, status, status_hi, reason, officer, certificate, history[], created_at, updated_at, payload: {answers, documents}, precheck}]`; decide with `PATCH /applications/{id}` `{"status": "under_review"\|"approved"\|"rejected", "reason": "...", "officer": "..."}` (reason required to reject; approving issues a certificate pullable via the e-District mock) |
| Insights | `GET /analytics/rejections?service_id=` → `{prechecks_total, precheck_failures_total, precheck_failures_by_code[], precheck_failures_by_reason: [{service_id, code, reason, count, share_pct}], officer_rejections_total, officer_rejections_by_reason[], applications_by_status}` |
| MCP live view (demo) | the MCP server log shows `tools changed: added widow_pension v1` within ~3 s of a publish: `docker compose logs -f mcp` |

Demo moment (UC9): publish `widow_pension` in the console → within ~3 s the agent can serve it.

### 2.1 Studio endpoints
| Call | What |
|---|---|
| `GET /studio/samples` | demo rule files with their text |
| `POST /studio/reset` `{"applications": false}` | back to the starting services |
| `GET /studio/live/state` | tools, services and recent events of the MCP server |
| `GET /studio/live/events?after=<seq>` | SSE: `spec_detected`, `tool_registered`, `tool_removed`, `spec_removed`, `clients_notified`, `tool_called` |
| `POST /studio/live/call` `{"name", "arguments"}` | run a tool through a real MCP client |
| `GET` / `POST /studio/session` | is it locked / unlock with `{"key"}` (only when `KAAGAZ_STUDIO_KEY` is set) |
