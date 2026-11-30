# 8. Security, privacy and reliability

## Access
`KAAGAZ_STUDIO_KEY` unset (local): everything is open. Set (public): 

| Open | Needs the key |
|---|---|
| site, assistant and its API | Studio actions, spec changes, reset |
| reading services and rules (`GET /services`) | applications, analytics |
| mock government APIs (their own demo keys) | `/mcp`, `/live/*` |

Services send the key as `X-Kaagaz-Key`. The browser gets an HttpOnly, SameSite=Strict cookie holding an HMAC of the
key, not the key itself. Comparisons are constant-time.

`KAAGAZ_RATE_LIMIT` counts costly calls (`/chat`, `/voice`, `/stt`, `/tts`, `/upload`, `/ws/stt`) per visitor per minute.
Behind Render the visitor is the last `X-Forwarded-For` entry, which a client cannot forge.

## Secrets
API keys live only in `.env` (git-ignored, excluded from the image) or the host's environment, and never reach the
browser. `.env.example` lists names only.

## Untrusted input
- Uploads: type checked by content, size-limited, stored under a hash.
- File routes accept only strict name patterns.
- The Studio and assistant build pages from text nodes; rule files and citizen text are never inserted as HTML.
- YAML is read with `safe_load` and validated before use.
- Text printed on a paper could try to instruct the model. It can influence wording at most: checks, fees and status
  come from code, and submission needs consent in the citizen's own message.

## When something fails
| Fails | Result |
|---|---|
| Sarvam live | browser speech, then record-and-send, then typing |
| Sarvam speech | cached audio, then browser voice, then text |
| Gemini | Groq, three models in turn |
| All language models | replies from rules and tool results; an answer may be asked again |
| Vision | a clear message; details can be spoken instead |
| MCP server | the app keeps its last service list; tools return within seconds of a restart |
| govapi unreachable | the MCP server keeps current tools |
| One bad rule file | refused at upload; if stored, skipped alone |
| Agent restart | sessions reload from disk; an unknown session starts again |

## Known gaps, honestly
- Demo storage is SQLite on one machine: no backups, no user accounts, no encryption at rest.
- Anyone with an application number can ask for its status; numbers are sequential. Production needs an OTP.
- Original photos are kept until the volume is deleted. Production needs a retention period and consent screen.
- The rate limit is in memory, per process.
- The mock e-District keys are public demo values.

## Tests
170 tests (`docker compose --profile test run --rm tests`, no keys, about 80 s): rules, four personas, govapi and mock
contracts, locations, vision with a fake model, MCP end to end, the agent by typing, voice against a fake Sarvam, live
transcription against a fake realtime server, access key, rate limit, consent, and repeatable reset. Not automated:
the browser UI and real AI services; those were checked by hand.
