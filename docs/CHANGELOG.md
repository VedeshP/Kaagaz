# Changelog

All notable changes to Kaagaz, phase by phase. Format: Keep a Changelog (`Added / Changed / Fixed / Removed`).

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
