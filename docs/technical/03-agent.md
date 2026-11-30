# 3. Agent and conversation

Code: `agent/core.py` (`Agent.run_turn`), `llm.py`, `session.py`, `mcp_client.py`, `main.py`, `prompts/system_hi.md`.

## Who decides what
| Decision | Made by |
|---|---|
| What the sentence means (facts in it) | language model, small forced call |
| Which service, when the citizen names one and asks for it | code (name match + intent words) |
| Which service, otherwise | language model calling `set_service` |
| Prerequisite first? | code, from the rule file |
| Next question | code, from the rule file |
| Is there a problem, what to say about it | rules engine; the text is in the rule file |
| Submit? | code: explicit consent only |
| Fee, office, days, application number, status | tool results |
| Explanations, out-of-scope, unclear requests | language model |

## A turn, step by step
1. **Photos** in the turn are read through `extract_document` and stored in the session.
2. **Quick service choice.** No service yet, the text names exactly one published service, contains a wish ("चाहिए",
   "बनवाना", "apply"...) and no negation or status word: `set_service` directly.
3. **Capture.** If an interview is running, `capture_answers` makes one forced `save_answers` call with only this
   service's keys. Afterwards, in code: `map_answer_keys` renames invented keys, `normalize_choices` maps spoken words
   to options (खेती to `agriculture`), and a choice the model dropped is recovered for the question just asked.
4. **Quick reply** (`quick_reply`), no model:
   - photos only: precheck if nothing is missing, otherwise the list of missing papers;
   - status question: `get_application_status`, or "not submitted yet";
   - consent: `__submit`;
   - an answer was saved: the next required question, then the paper list, then precheck.
5. **Otherwise the model loop:** up to 8 tool rounds, 45 seconds. Tools are listed fresh; other services' tools are
   hidden while one is active. Tool arguments are filled from the session on the server (answers, papers, prerequisite
   refs), so the model cannot alter them by forgetting or inventing.
6. **Grounding.** Submission and precheck outcomes are spoken from tool results (`outcome_phrase`) whatever the model
   wrote. Interview turns use the file's question. The prerequisite explanation is always spoken first.
7. **Fallback.** No model available: `fallback_reply` answers from what the tools already know.

The response carries `model`: `rules` (no conversation model), a provider name, or `fallback:tools`.

## Consent
`__submit` runs only if the last precheck passed and the citizen said "submit it", or a plain yes right after Kaagaz
asked whether to submit. Negations and questions are excluded. Separately, `dispatch` refuses `__submit` on any turn
that asks about status, even if a model calls it. This exists because a small model once did exactly that.

## Prerequisites
`_set_service` looks at the file's `prerequisites`. If one is missing, the active service becomes the prerequisite, the
original is kept as `goal_service`, and a `prerequisite` event is sent. After submission the reply mentions the goal.

## Session
`Session` holds service, goal, stage, answers, papers, prerequisite refs, last precheck, application, PDF link and
history. Stages: `start`, `collecting_answers`, `collecting_documents`, `prechecking`, `ready`, `submitted`. Kept in
memory and mirrored to a JSON file, so it survives a restart. Everything sent to the browser or the model is masked.

For the model, a compact `[STATE]` line carries the current truth; earlier turns keep only what was said (last 8
messages). Tool schemas are slimmed, which cut a call from about 5,600 to 2,200 tokens.

## Language models
`FallbackLLM` tries Gemini (two models), then Groq (`gpt-oss-120b`, `qwen3.8-27b`, `gpt-oss-20b`).
- Billing or key failure: that provider is skipped for 10 minutes (`common/breaker.py`).
- Rate limit: next provider; if all are limited, one 8-second wait and a second pass.
- Messages are stored in a neutral format; `native` keeps provider-specific parts such as thought signatures.

## HTTP surface
`/session`, `/chat`, `/voice`, `/upload`, `/stt`, `/tts`, `/ws/stt`, `/pdf`, `/status`, `/live-services`, `/specimens`:
see [FRONTEND_API.md](../FRONTEND_API.md).
