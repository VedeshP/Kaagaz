# 4. Rules engine

Code: `rules/engine.py`, `rules/services.py`, `common/spec.py`, `common/text.py`. Pure functions, no network, no AI.

## Inputs and output
`precheck(spec, answers, documents, prerequisite_refs, today)` returns `ok`, counts and a list of issues. Each issue has
a `code`, a stable `reason` key (for analytics and tests), `severity`, Hindi and English fix text, and details such as
the two values and the score. `ok` means no error-severity issue.

Order: missing prerequisite, not eligible, real problems (errors first), then things still to collect.

## Field references
`answers.<key>`, `<doc>.<field>`, or a `one_of` group (`income_proof.date`), which resolves to the paper supplied.

## Checks
| Type | How |
|---|---|
| `name_match` | `token_sort_ratio`, default threshold 90 |
| `address_match` | `token_set_ratio`, default 80; different PIN codes are always an error |
| `field_present` | value exists; can stand for a missing prerequisite |
| `field_equals` | values equal, or equal to a constant |
| `dob_match` | parsed dates compared; a year-only date counts as a near match |
| `doc_recency` | not older than `max_age_days` |
| `value_range` | two numbers within `tolerance_pct` |

## How names are compared
1. Remove honorifics and punctuation; compare in the original script.
2. Transliterate Devanagari to Latin, fold spelling variants, compare again. Take the higher score, so रमेश कुमार वर्मा
   equals Ramesh Kumar Verma.
3. The Hindi sibling field (`name_hi`) is tried as well; same-script pairs are preferred.
4. **Initials:** with `allow_initials`, "Ramesh K. Verma" and "Ramesh Kumar Verma" give a *warning* even above the
   threshold, because an officer may still return it. (Their score is 87.5.)
5. **Conflict:** one clearly different word is a mismatch whatever the total score. "Suresh Kumar Verma" and "Ramesh
   Kumar Verma" score about 89 but are different people.

Addresses use a token *set* ratio, so a short address inside a longer one still matches.

## Eligibility
Each rule is `field op value` with `error` or `warning`. Operators: `<= < >= > == != in not_in`. Values are coerced (text
numbers, हाँ/yes to true). An unknown value is reported as unknown, not as a failure.

## Questions, papers, prerequisites
`next_questions` returns unanswered questions, required first. `required_documents` hides optional alternatives already
offered in a `one_of` group. `resolve_prerequisites` returns an ordered plan (depth-first) and rejects cycles.

## Adding a service
Write a YAML file ([schema](../../specs/SCHEMA.md)) and publish it. Adding a new *check type* is the only case that needs
code: a function in `engine.py` and the name in `CheckType`.
