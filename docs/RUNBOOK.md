# Runbook

How to install, configure and run Kaagaz. All commands run from the repo root (`Kaagaz/`).

## 1. Prerequisites
- Python ≥ 3.11 (developed on 3.13)
- ffmpeg on `PATH` (audio conversion for speech-to-text)
- Chrome (browser speech fallback)

## 2. Install
```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## 3. Configure keys
```powershell
Copy-Item .env.example .env
```
Fill in at least `SARVAM_API_KEY` (https://indus.sarvam.ai) and `GEMINI_API_KEY` (https://aistudio.google.com).
`GROQ_API_KEY` is an optional fallback.

## 4. Check the install
```powershell
python -c "import fastapi, fastmcp; print('ok')"
```

## 5. Run services
_Filled in as each phase lands (govapi → mcp_server → agent → web)._

## 6. Tests
```powershell
pytest
```

## 7. Demo
_See Phase 8._
