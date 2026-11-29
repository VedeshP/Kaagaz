"""MCP server settings, read from the environment (see .env.example)."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _env(name: str, default: str) -> str:
    return os.getenv(name) or default


GOVAPI_URL = _env("GOVAPI_URL", "http://127.0.0.1:8010").rstrip("/")
SPEC_SOURCES = {s.strip() for s in _env("KAAGAZ_SPEC_SOURCES", "govapi").split(",") if s.strip()}
SPECS_DIR = Path(_env("KAAGAZ_SPECS_DIR", str(ROOT / "specs")))
POLL_SECONDS = float(_env("KAAGAZ_POLL_SECONDS", "3"))
APISETU_HEADERS = {
    "X-APISETU-CLIENTID": _env("GOVAPI_CLIENT_ID", "kaagaz-demo-client"),
    "X-APISETU-APIKEY": _env("GOVAPI_API_KEY", "kaagaz-demo-key"),
}
MCP_HOST = _env("MCP_HOST", "127.0.0.1")
MCP_PORT = int(_env("MCP_PORT", "8011"))
MCP_PATH = _env("MCP_PATH", "/mcp")
