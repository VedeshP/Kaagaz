# 6. Documents and vision

Code: `vision/store.py`, `doctypes.py`, `extract.py`, `compare.py`; `common/masking.py`, `common/location.py`.

## Upload
`POST /upload` accepts JPEG, PNG, WEBP or HEIC up to 15 MB, checked by content rather than file name. The id is the first
16 hex characters of the SHA-256, so the same photo is stored once and ids cannot point elsewhere on disk. Reading
starts at once in the background; the next `/chat` waits for it.

## Reading
1. Cache lookup by SHA-256 of image, paper type and prompt version. SPECIMEN images have committed readings in
   `data/documents/extractions/`, so they cost no AI call.
2. Phone photos are turned upright (EXIF) and reduced to 1600 px.
3. Providers in order: Gemini, Gemini lite, Groq `qwen3.8-27b`, each with a JSON schema for that paper type.
4. `normalise`: dates to ISO (keeping the printed form), numbers parsed, IDs masked, PIN taken from the address, yearly
   income from a monthly salary (noted as derived).

Known papers have templates (`doctypes.py`): identity card, ration card with member table, salary slip, self-declaration,
death and income certificates, bank passbook. Any other paper in a rule file is read generically from its field list.

The prompt insists on copying exactly: no spelling fixes and no expanded initials. "Ramesh K. Verma" must stay so, or the
mismatch would disappear.

Returned: fields, confidence per field, `low_confidence` (below 0.6, confirm with the citizen), `doc_type_matches`,
`is_specimen`, legibility, missing fields.

**Accuracy:** 186 of 187 fields on 15 SPECIMEN images, three of them simulated phone photos. Real papers will do worse.

## Comparing
Service rules run in `__precheck` (document 4). `compare_documents` is a generic view across papers: each pair gets
`match`, `minor_variant` or `mismatch` with a Hindi reason. Neither uses AI.

## Places
`resolve_location` maps speech to LGD district, tehsil and village codes using the Uttar Pradesh slice of the directory
(gzip JSON, loaded in about 3 s at start-up): exact alias, then fuzzy match on the transliterated form, then a
consonant skeleton that ignores vowel spelling. A village is accepted only at 95 or more and clearly ahead of the next;
otherwise the citizen chooses. `validate_pincode` asks the India Post PIN API (cached) and falls back to LGD.

## PDF
`agent/pdf.py` draws a bilingual draft with Pillow and libraqm. libraqm shapes Devanagari conjuncts correctly; the Docker
build fails if it is missing. Which fields appear comes from `form_fields` in the rule file.

## Privacy
- 12-digit numbers become `XXXX XXXX 1234`; other 11 to 18 digit runs (accounts) keep the last four. Mobile numbers stay.
- Masking is applied after reading, in session output, and again before an application is stored.
- The original photos stay in the uploads volume and are sent to the vision provider. That is why the demo forbids real
  papers.
