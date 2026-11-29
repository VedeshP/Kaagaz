"""Skip a provider for a while after a billing/auth failure, so every call doesn't retry a dead key.

Used by the vision and LLM fallback chains. Rate limits (429) are not "dead": they recover fast,
so they only fall through to the next provider for that call.
"""

from __future__ import annotations

import time

DEAD_SECONDS = 600
_dead_until: dict[str, float] = {}
_FATAL_MARKERS = ("402", "prepayment credits", "api key not valid", "api_key_invalid", "permission_denied",
                  "401", "403", "not set")


def is_dead(name: str) -> bool:
    return _dead_until.get(name, 0) > time.time()


def record_failure(name: str, error: Exception | str) -> None:
    text = str(error).casefold()
    if any(m in text for m in _FATAL_MARKERS):
        _dead_until[name] = time.time() + DEAD_SECONDS


def reset() -> None:
    _dead_until.clear()
