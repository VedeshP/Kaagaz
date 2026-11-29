"""Agent backend settings (see .env.example)."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def env(name: str, default: str) -> str:
    return os.getenv(name) or default


MCP_URL = env("KAAGAZ_MCP_URL", "http://127.0.0.1:8011/mcp")
GOVAPI_URL = env("GOVAPI_URL", "http://127.0.0.1:8010").rstrip("/")
AGENT_HOST = env("AGENT_HOST", "127.0.0.1")
AGENT_PORT = int(env("AGENT_PORT", "8012"))
LLM_MODEL = env("KAAGAZ_LLM_MODEL", "gemini-3.8-flash")
LLM_FALLBACK_MODEL = env("KAAGAZ_LLM_FALLBACK_MODEL", "gemini-3.5-flash-lite")
# Comma-separated: each Groq model has its own free-tier token budget, so a 429 moves to the next.
GROQ_LLM_MODELS = [m.strip() for m in env("KAAGAZ_GROQ_LLM_MODEL",
                                          "openai/gpt-oss-120b,qwen/qwen3.8-27b,openai/gpt-oss-20b").split(",") if m.strip()]
MAX_TOOL_CALLS = int(env("KAAGAZ_MAX_TOOL_CALLS", "8"))
TURN_TIMEOUT = float(env("KAAGAZ_TURN_TIMEOUT", "45"))
SESSIONS_DIR = ROOT / "data" / "sessions"
OUTPUT_DIR = ROOT / "data" / "output"
