# Service rule spec schema

A spec describes one government service so that Kaagaz can generate MCP tools for it at runtime.
The source of truth is `common/spec.py` (Pydantic `RuleSpec`). Specs are YAML or JSON. Unknown keys
are kept, so departments can add metadata (`notes`, `portal`, `appeal`...) freely.

Upload with `POST /services/specs` on govapi (or the console), then `POST /services/{id}/publish`.
A new service starts as a **draft**; only **published** services become MCP tools.

## Top level

| key | type | notes |
|---|---|---|
| `id` | `snake_case` str | **required**. Tool prefix: `<id>__precheck` etc. |
| `name` (alias `name_en`), `name_hi` | str | `name` is required |
| `state`, `authority`, `department`, `description` | str | `state` defaults to `UP` |
| `version` | int | govapi bumps it on each changed upload |
| `sla_days`, `fee_inr` | number | |
| `source_urls` | list of URLs | where each rule comes from |
| `issues_certificate` | str | e-District doctype (`incer`, `dtcer`...). On officer approval govapi issues one, pullable via `/edistrictup/v3/<doctype>/certificate` |
| `prerequisites` | list of service ids | must be done first (widow_pension → income_certificate) |
| `questions`, `required_docs`, `checks`, `eligibility`, `form_fields` | lists | below |
| `extra_checks` | list of dict | checks this engine may not know yet; known types run, others are skipped |

## Question
`key` (snake_case, required), `type` (`string` `number` `integer` `boolean` `date` `choice`;
aliases `text`, `bool`), `ask_en`, `ask_hi`, `options` (alias `choices`), `required` (default true).

## RequiredDoc
`id` (required), `name_en`, `name_hi`, `fields` (fields to extract), `optional` (default false),
`one_of` (doc ids, any one of which satisfies this doc), `verify_via` (e-District doctype).

## Field references
- `answers.<key>`: a citizen answer
- `<doc_id>.<field>`: an extracted document field
- `<group_id>.<field>`: for a `one_of` group, whichever member doc was supplied
- a bare `<doc_id>` in `docs:` means its default field (`name` / `address`)
- similarity checks also try the Hindi sibling field `<field>_hi` (e.g. `aadhaar.name_hi`)

## Check
Common keys: `type`, `severity` (`error` blocks submit, `warning` does not), `fix_en`, `fix_hi`
(may use `{a}`, `{b}` = the compared values, and `{date}`). Instead of `docs`/`fields`/`field`/`compare_to`
you may write `refs: [...]`; it is mapped by check type.

| type | keys | meaning |
|---|---|---|
| `name_match` | `docs`, `threshold` (default 90), `allow_initials`, `match_any_member` | rapidfuzz token_sort_ratio after removing honorifics, on both the same-script text and a Devanagari→Latin transliteration (रमेश कुमार वर्मा ≈ Ramesh Kumar Verma). The first ref is compared with each of the others. `allow_initials`: "Ramesh K. Verma" vs "Ramesh Kumar Verma" is always reported, as a warning. `match_any_member`: also accept any name in that doc's `members` |
| `address_match` | `docs`, `threshold` (default 80) | token_set_ratio (a short address inside a longer one matches). **Different PIN codes are always an error** |
| `field_present` | `fields`, `blocks_on_prerequisite` | each ref is non-empty (fields of a document not yet supplied are reported once as `missing_document`) |
| `field_equals` | `fields`, `value` | all present values (and `value`) equal, ignoring spaces and case |
| `dob_match` | `fields` | dates equal (`YYYY-MM-DD`, `DD/MM/YYYY`, `DD-MM-YYYY`, `DD.MM.YYYY`); year-only on one doc → warning |
| `doc_recency` | `field`, `max_age_days` (or `max_age_months`) | the date is not older than the limit |
| `value_range` | `field`, `compare_to`, `tolerance_pct` | numbers within ±tolerance % |

## Rule (eligibility)
`field` (an answer key, or a `doc.field` ref), `op` (`<=` `<` `>=` `>` `==` `!=` `in` `not_in`), `value`,
`severity` (`error`/`block` makes the citizen ineligible; `warning`/`warn` is only reported),
`message_en`, `message_hi`. Strings compare case-insensitively; हाँ/haan/yes read as true.

## FormField
`key`, `label_en`, `label_hi`, `source`: `answer` (same key), `answer:<key>`, or `doc:<doc_id>.<field>`.

## Precheck output
```json
{"service_id": "...", "ok": true, "errors": 0, "warnings": 1,
 "issues": [{"code": "name_mismatch", "reason": "name_match:aadhaar.name~ration_card.head_name",
             "severity": "warning", "message_en": "...", "fix_en": "...", "fix_hi": "...", "details": {}}],
 "eligibility": {"eligible": true, "failed": [], "warnings": [], "unknown": []}}
```
Issues are sorted: prerequisites, eligibility, real problems (errors first), then items still to collect.
Codes: `missing_answer`, `missing_document`, `missing_field`, `missing_prerequisite`, `name_mismatch`,
`address_mismatch`, `field_mismatch`, `dob_mismatch`, `stale_document`, `unreadable_date`,
`value_out_of_range`, `not_eligible`. `reason` is a stable key (`<check type>:<refs>`,
`prerequisite_missing:<service>`) used for analytics and tests.
