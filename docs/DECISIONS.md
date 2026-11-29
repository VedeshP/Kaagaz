# Decisions

Short ADR-style log. Newest at the bottom.

## 2026-11-29 — Python 3.13 virtualenv inside the repo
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
