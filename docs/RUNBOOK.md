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
### Government platform (govapi) — port 8010
```powershell
uvicorn govapi.main:app --port 8010
```
- API docs: http://127.0.0.1:8010/docs
- First start creates `data/govapi.db` and seeds it: `income_certificate` published, `widow_pension` draft,
  plus fictional certificates.
- Reset the database: `python -m govapi.seed`

Try the mock e-District pull (real API Setu contract) — save the body to `pull.json` first:
```json
{"txnId": "f7f1469c-29b0-4325-9dfc-c567200a70f7", "format": "pdf",
 "certificateParameters": {"ApplicationNo": "UPINC2026000102", "CertificateID": "INCER5512340988"}}
```
```powershell
curl.exe -X POST http://127.0.0.1:8010/edistrictup/v3/incer/certificate -H "Content-Type: application/json" -H "X-APISETU-CLIENTID: kaagaz-demo-client" -H "X-APISETU-APIKEY: kaagaz-demo-key" --data-binary "@pull.json" -o cert.pdf
```
Without the two headers it returns `401 {"error":"invalid_authentication",...}`.

Environment variables (all optional): `GOVAPI_DB`, `GOVAPI_SEED_SPECS` (published at first start),
`GOVAPI_SEED_DRAFTS` (drafts at first start), `GOVAPI_CLIENT_ID` / `GOVAPI_API_KEY` (mock credentials,
default `kaagaz-demo-client` / `kaagaz-demo-key`).

### Dynamic MCP server — port 8011
Start govapi first, then:
```powershell
python -m mcp_server
```
- Streamable HTTP endpoint: http://127.0.0.1:8011/mcp
- stdio (Claude Desktop / MCP Inspector): `python -m mcp_server --transport stdio`
- Within `KAAGAZ_POLL_SECONDS` (default 3) of a publish/unpublish on govapi, tools are added/removed and
  `notifications/tools/list_changed` is sent. Watch the log line `tools changed: added widow_pension v1`.

Environment variables (all optional): `GOVAPI_URL` (default `http://127.0.0.1:8010`), `KAAGAZ_SPEC_SOURCES`
(`govapi`, `dir` or `govapi,dir`), `KAAGAZ_SPECS_DIR`, `KAAGAZ_POLL_SECONDS`, `MCP_HOST`, `MCP_PORT`, `MCP_PATH`.

Try the live publish (second terminal):
```powershell
curl.exe -X POST http://127.0.0.1:8010/services/widow_pension/publish
```

_Agent and web app: added in later phases._

### Location data (LGD)
`data/lgd/up_lgd.json.gz` is committed, so nothing needs downloading. To rebuild it from the latest LGD mirror:
```powershell
pip install -r requirements-dev.txt
python scripts/build_lgd_slice.py
```
PIN lookups are cached in `data/cache/pincode/` (git-ignored); without internet, LGD data is used instead.

## 6. Tests
```powershell
python -m pytest -q
```
No API keys needed. Covers rules engine units, the 4 personas against document ground truth, govapi + mock contract tests, and an end-to-end MCP smoke test that starts govapi and the MCP server itself on spare ports (about 15 s; set `KAAGAZ_SKIP_SMOKE=1` to skip it).

## 7. Demo
_See Phase 8._
