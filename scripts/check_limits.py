"""Are the AI keys working, and how much Groq allowance is left right now?

Run before a demo:  docker compose --profile tools run --rm tools python scripts/check_limits.py
Cost: one tiny request per Groq model and one per Gemini model; Sarvam is not called (its balance is only on
its dashboard). Groq reports requests left today and tokens left this minute; tokens per day is not reported.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent import config  # noqa: E402


def groq(model: str) -> str:
    key = os.getenv("GROQ_API_KEY")
    if not key:
        return "no GROQ_API_KEY"
    r = httpx.post("https://api.groq.com/openai/v1/chat/completions", headers={"Authorization": f"Bearer {key}"},
                   json={"model": model, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 1}, timeout=30)
    h = r.headers
    if r.status_code == 429:
        return f"RATE LIMITED, try again in {h.get('retry-after', '?')} s"
    if r.status_code != 200:
        return f"FAILED {r.status_code}: {r.text[:120]}"
    return (f"ok   requests left today {h.get('x-ratelimit-remaining-requests')}/{h.get('x-ratelimit-limit-requests')}"
            f"   tokens left this minute {h.get('x-ratelimit-remaining-tokens')}/{h.get('x-ratelimit-limit-tokens')}")


def gemini(model: str) -> str:
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return "no GEMINI_API_KEY"
    r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                   headers={"x-goog-api-key": key}, timeout=30,
                   json={"contents": [{"parts": [{"text": "hi"}]}], "generationConfig": {"maxOutputTokens": 1}})
    if r.status_code == 200:
        return "ok"
    reason = {402: "no credit (billing project with an empty balance)", 429: "rate limited", 403: "key not allowed",
              400: "bad key or model"}.get(r.status_code, "")
    return f"FAILED {r.status_code} {reason}"


def main() -> None:
    for title, models, check in (("Gemini (tried first)", [config.LLM_MODEL, config.LLM_FALLBACK_MODEL], gemini),
                                 ("Groq (backup)", config.GROQ_LLM_MODELS, groq)):
        print(title)
        for m in models:
            try:
                print(f"  {m:28} {check(m)}")
            except httpx.HTTPError as e:
                print(f"  {m:28} unreachable: {type(e).__name__}")
    print("Sarvam (voice)\n  key " + ("set" if os.getenv("SARVAM_API_KEY") else "MISSING")
          + "; balance: https://indus.sarvam.ai/billing")


if __name__ == "__main__":
    main()
