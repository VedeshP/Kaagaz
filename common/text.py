"""Text normalisation shared by the rules engine and mocks.

Names and addresses arrive in Latin script (document OCR), Devanagari (Hindi speech-to-text,
Hindi fields on documents) or a mix. `fold()` maps both scripts to one comparable Latin form:
Devanagari is transliterated (ITRANS, with final-schwa deletion: रमेश -> ramesh) and common
spelling variants are collapsed (aa->a, ee->i, w->v ...).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from indic_transliteration import sanscript
from indic_transliteration.sanscript import transliterate

_DEVA = re.compile(r"[ऀ-ॿ]")
_DEVA_WORD = re.compile(r"([ऀ-ॿ]+)([^ऀ-ॿ]*)")

HONORIFICS = {
    "shri", "sri", "sh", "smt", "shrimati", "kumari", "km", "kum", "mr", "mrs", "ms", "dr",
    "late", "swargiya", "mohd", "md",
    "श्री", "श्रीमती", "कुमारी", "कु", "स्व", "स्वर्गीय", "मो", "डॉ",
}
# Same honorifics after folding, so they are removed from transliterated text too.
_FOLDED_HONORIFICS: set[str] = set()


def is_devanagari(s: Any) -> bool:
    return bool(_DEVA.search(str(s)))


def to_latin(s: str) -> str:
    """Devanagari -> lowercase Latin (ITRANS, final schwa dropped). Latin text is returned as is."""
    if not is_devanagari(s):
        return s
    out = []
    for w in s.split():
        m = _DEVA_WORD.fullmatch(w)
        if not m:  # mixed or Latin token
            out.append(w)
            continue
        core, tail = m.groups()
        t = transliterate(core, sanscript.DEVANAGARI, sanscript.ITRANS)
        if tail.startswith("."):  # के. / आर. is an initial -> first consonant only
            out.append(t[0].lower() + tail)
            continue
        # ITRANS: short 'a' lowercase, long 'A' uppercase -> drop only an inherent final short a
        if len(t) > 2 and t.endswith("a") and t[-2] not in "aeiouAEIOU":
            t = t[:-1]
        t = (t.replace("Sh", "sh").replace("S", "sh").replace("~N", "n").replace("N", "n")
             .replace("M", "n").replace("T", "t").replace("D", "d").replace("R^i", "ri")
             .replace("RRi", "ri").replace(".h", "").replace(".n", "n"))
        out.append(t.lower() + tail)
    return " ".join(out)


def strip_punct(s: str) -> str:
    """Drop punctuation/symbols but keep letters, digits and combining marks (matras)."""
    return "".join(" " if unicodedata.category(ch)[0] in "PS" else ch for ch in s)


def fold(s: Any) -> str:
    """Script- and spelling-insensitive form used for fuzzy comparison."""
    s = to_latin(str(s))
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    for a, b in (("aa", "a"), ("ee", "i"), ("ii", "i"), ("oo", "u"), ("uu", "u"),
                 ("w", "v"), ("ph", "f"), ("z", "j"), ("q", "k"), ("x", "ksh"), ("y", "i")):
        s = s.replace(a, b)
    return " ".join(s.split())


def _folded_honorifics() -> set[str]:
    if not _FOLDED_HONORIFICS:
        _FOLDED_HONORIFICS.update(fold(h) for h in HONORIFICS)
    return _FOLDED_HONORIFICS


def norm_name(s: Any) -> str:
    """Same-script normalisation: casefold, no punctuation, no honorifics."""
    return " ".join(w for w in strip_punct(str(s).casefold()).split() if w not in HONORIFICS)


def fold_name(s: Any) -> str:
    """Cross-script normalisation of a person's name."""
    # Transliterate before stripping punctuation, so "के." is still read as an initial.
    return " ".join(w for w in fold(norm_name(to_latin(str(s)))).split() if w not in _folded_honorifics())


def norm_address(s: Any) -> str:
    return " ".join(strip_punct(str(s).casefold()).split())


def fold_address(s: Any) -> str:
    return fold(norm_address(s))


def norm_value(v: Any) -> str:
    return re.sub(r"\s+", "", str(v)).casefold()


PIN_RE = re.compile(r"(?<!\d)([1-9]\d{5})(?!\d)")


def extract_pin(s: Any) -> str | None:
    """Last 6-digit PIN in an address ('... Uttar Pradesh - 226301' -> '226301')."""
    found = PIN_RE.findall(str(s or ""))
    return found[-1] if found else None
