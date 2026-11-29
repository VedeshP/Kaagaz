"""Privacy helpers: never keep or show full ID numbers."""

from __future__ import annotations

import re
from typing import Any

_AADHAAR = re.compile(r"(?<!\d)(\d{4})[\s-]?(\d{4})[\s-]?(\d{4})(?!\d)")
_LONG_DIGITS = re.compile(r"(?<!\d)\d{11,18}(?!\d)")  # bank account numbers (10-digit mobiles stay)


def mask_text(s: str) -> str:
    """12-digit numbers -> 'XXXX XXXX 1234'; other 11-18 digit runs -> 'XXXXXX1234'."""
    s = _AADHAAR.sub(lambda m: f"XXXX XXXX {m.group(3)}", s)
    return _LONG_DIGITS.sub(lambda m: "X" * (len(m.group()) - 4) + m.group()[-4:], s)


def mask(value: Any) -> Any:
    """Recursively mask every string in a JSON-like value."""
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, dict):
        return {k: mask(v) for k, v in value.items()}
    if isinstance(value, list):
        return [mask(v) for v in value]
    return value
