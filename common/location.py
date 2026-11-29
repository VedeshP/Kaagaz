"""Resolve spoken/typed places to official LGD codes (Uttar Pradesh slice).

Data: data/lgd/up_lgd.json.gz (real LGD, built by scripts/build_lgd_slice.py) plus the hand-made
Hindi alias table data/lgd/aliases_hi.csv (LGD has English-only district/tehsil names and Hindi
names for only ~10% of UP villages).

Matching, per level (district -> tehsil -> village):
1. exact match on an alias / Hindi name / English name (after folding);
2. fuzzy match (rapidfuzz) on the folded Latin form, so "मोहनलालगंज" finds "Mohanlalganj";
3. a consonant-skeleton comparison that ignores vowel spelling (mohanalalaganj ~ mohanlalganj).
Narrowed by any district / tehsil / PIN the citizen mentioned. If several villages stay close,
`needs_choice` tells the agent to ask the citizen to pick.
"""

from __future__ import annotations

import csv
import gzip
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from rapidfuzz import fuzz, process

from .text import fold

ROOT = Path(__file__).resolve().parent.parent
SLICE = ROOT / "data" / "lgd" / "up_lgd.json.gz"
ALIASES = ROOT / "data" / "lgd" / "aliases_hi.csv"

# Words that label a place rather than name it (Hindi, Hinglish, English).
STOPWORDS = {
    "gram", "gaon", "gav", "gaanv", "village", "vill", "tehsil", "tahsil", "tahasil", "district", "dist",
    "jila", "zila", "zilla", "mohalla", "mohall", "ward", "post", "thana", "block", "pin", "pincode",
    "uttar", "pradesh", "up", "me", "mein", "se", "ka", "ki", "ke", "hai", "hun", "rahte", "rehte", "rahta",
    "rahti", "main", "hum", "ham", "mera", "meri", "hamara", "and", "aur", "in", "of", "the", "near",
}
STOPWORDS_HI = {"ग्राम", "गाँव", "गांव", "गाव", "तहसील", "जिला", "ज़िला", "मोहल्ला", "वार्ड", "पोस्ट", "थाना", "ब्लॉक",
                "पिन", "उत्तर", "प्रदेश", "में", "से", "का", "की", "के", "है", "हूँ", "हूं", "रहते", "रहता", "रहती",
                "मैं", "हम", "मेरा", "मेरी", "हमारा", "और", "पास"}
VILLAGE_CONFIDENT = 95  # below this, villages are offered as choices, never auto-picked
PIN_RE = re.compile(r"(?<!\d)([1-9]\d{5})(?!\d)")


def skeleton(s: str) -> str:
    """Consonant skeleton: folded, no spaces, no 'a' after the first letter, no doubled letters."""
    f = fold(s).replace(" ", "")
    if not f:
        return ""
    s2 = f[0] + re.sub(r"a", "", f[1:])
    return re.sub(r"(.)\1+", r"\1", s2)


def _key(s: str) -> str:
    return fold(s).replace(" ", "")


def place_score(query: str, name: str) -> float:
    """0-100 similarity between a spoken place and an official name, script-insensitive."""
    a, b = _key(query), _key(name)
    if not a or not b:
        return 0.0
    if a == b:
        return 100.0
    return round(max(fuzz.ratio(a, b), 0.97 * fuzz.ratio(skeleton(query), skeleton(name))), 1)


@dataclass
class Unit:
    level: str
    code: str
    name: str
    name_hi: str = ""
    parent: str | None = None  # district code for tehsils, tehsil code for villages
    pins: list[str] = field(default_factory=list)
    category: str = ""
    keys: set[str] = field(default_factory=set)  # exact-match keys (folded, no spaces)


class Gazetteer:
    def __init__(self, slice_path: Path = SLICE, aliases_path: Path = ALIASES) -> None:
        with gzip.open(slice_path, "rt", encoding="utf-8") as f:
            data = json.load(f)
        self.meta = {k: data[k] for k in ("source", "index", "observed_on", "built_at")}
        aliases: dict[tuple[str, str], tuple[str, list[str]]] = {}
        if aliases_path.exists():
            with aliases_path.open(encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    extra = [a.strip() for a in (row["aliases"] or "").split(";") if a.strip()]
                    aliases[(row["level"], row["lgd_code"])] = (row["name_hi"], extra)

        def unit(level, code, name, parent=None, pins=None, category="", name_hi=""):
            hi, extra = aliases.get((level, code), (name_hi, []))
            u = Unit(level, code, name, hi or name_hi, parent, pins or [], category)
            u.keys = {_key(x) for x in [name, u.name_hi, *extra] if x}
            return u

        self.districts = {d["code"]: unit("district", d["code"], d["name"]) for d in data["districts"]}
        self.subdistricts = {s["code"]: unit("subdistrict", s["code"], s["name"], s["district_code"])
                             for s in data["subdistricts"]}
        self.villages: dict[str, Unit] = {}
        for code, name, local, sub, cat, pins in data["villages"]:
            self.villages[code] = unit("village", code, name, sub, pins, cat, local)
        self.urban = {c: Unit("urban", c, n, l, None, p, "U", {_key(x) for x in (n, l) if x})
                      for c, n, l, p in data["urban_local_bodies"]}

        self.villages_by_sub: dict[str, list[str]] = {}
        self.villages_by_pin: dict[str, list[str]] = {}
        self.villages_by_key: dict[str, list[str]] = {}
        for v in self.villages.values():
            for k in v.keys:
                self.villages_by_key.setdefault(k, []).append(v.code)
            self.villages_by_sub.setdefault(v.parent, []).append(v.code)
            for p in v.pins:
                self.villages_by_pin.setdefault(p, []).append(v.code)
        # Folded search strings (both the English and the Hindi name) for fuzzy village search.
        self._village_choices = {f"{c}|{i}": _key(n) for c, v in self.villages.items()
                                 for i, n in enumerate(x for x in (v.name, v.name_hi) if x)}

    # ---------- views ----------

    def district_of(self, sub: Unit) -> Unit:
        return self.districts[sub.parent]

    def view(self, u: Unit, score: float | None = None) -> dict:
        out: dict = {"level": u.level, "code": u.code, "name_en": u.name, "name_hi": u.name_hi}
        if u.level == "village":
            sub = self.subdistricts[u.parent]
            out |= {"category": {"R": "rural", "U": "urban"}.get(u.category, ""), "pincodes": u.pins,
                    "subdistrict": self.view(sub), "district": self.view(self.district_of(sub))}
        elif u.level == "subdistrict":
            out["district"] = self.view(self.districts[u.parent])
        if score is not None:
            out["score"] = score
        return out

    # ---------- matching ----------

    def _best(self, phrases: list[str], units: list[Unit], threshold: float) -> tuple[Unit, float, str] | None:
        best = None
        for phrase in phrases:
            k = _key(phrase)
            if len(k) < 2:
                continue
            for u in units:
                if k in u.keys:
                    s = 100.0
                elif len(k) < 5:  # short words: exact match only, fuzzy is too loose
                    continue
                else:
                    s = max(place_score(phrase, n) for n in (u.name, u.name_hi) if n)
                if s >= threshold and (best is None or s > best[1] or (s == best[1] and len(phrase) > len(best[2]))):
                    best = (u, s, phrase)
        return best

    def search_villages(self, phrase: str, sub_codes: list[str] | None = None, pin: str | None = None,
                        limit: int = 5, threshold: float = 80) -> list[tuple[Unit, float]]:
        pool: list[str] | None = None
        if pin:
            pool = list(self.villages_by_pin.get(pin, []))
        if sub_codes:
            in_subs = [c for s in sub_codes for c in self.villages_by_sub.get(s, [])]
            pool = [c for c in pool if c in set(in_subs)] if pool is not None else in_subs
        q = _key(phrase)
        allowed = set(pool) if pool is not None else None
        exact = [c for c in self.villages_by_key.get(q, []) if allowed is None or c in allowed]
        if exact:
            return [(self.villages[c], 100.0) for c in exact[:limit]]
        if len(q) < 4:
            return []
        if pool is not None:
            choices = {f"{c}|{i}": _key(n) for c in pool
                       for i, n in enumerate(x for x in (self.villages[c].name, self.villages[c].name_hi) if x)}
        else:
            choices = self._village_choices
        hits = process.extract(q, choices, scorer=fuzz.ratio, limit=limit * 8, score_cutoff=threshold - 15)
        best: dict[str, float] = {}
        for _, _, key in hits:
            code = key.split("|")[0]
            v = self.villages[code]
            s = max(place_score(phrase, n) for n in (v.name, v.name_hi) if n)
            best[code] = max(best.get(code, 0), s)
        ranked = sorted(((self.villages[c], s) for c, s in best.items() if s >= threshold), key=lambda t: -t[1])
        return ranked[:limit]


@lru_cache(maxsize=1)
def gazetteer() -> Gazetteer:
    return Gazetteer()


def _phrases(text: str) -> dict[str, str]:
    """Candidate place phrases -> the comma part they came from (both without label words).

    Phrases are the 1-3 word n-grams of each part, longest first.
    """
    out: dict[str, str] = {}
    for part in (p for p in re.split(r"[,।;\n]+|\s-\s", text) if p.strip()):
        words = [w for w in re.split(r"[\s.:/()]+", part)
                 if w and w.casefold() not in STOPWORDS and w not in STOPWORDS_HI and not w.isdigit()]
        for n in (3, 2, 1):
            for i in range(len(words) - n + 1):
                out.setdefault(" ".join(words[i:i + n]), " ".join(words))
    return out


def resolve_location(text: str, district: str | None = None, tehsil: str | None = None,
                     pincode: str | None = None, limit: int = 5) -> dict:
    """Resolve free text like "हरिहरपुर, मोहनलालगंज, लखनऊ" to LGD district / tehsil / village.

    Returns the best match per level, ranked village candidates, and `needs_choice` when the
    agent should ask the citizen to pick between close villages.
    """
    g = gazetteer()
    full = " , ".join(x for x in (text, tehsil, district) if x)
    pin = pincode or (m.group(1) if (m := PIN_RE.search(text or "")) else None)
    part_of = _phrases(full)
    phrases = list(part_of)

    d_hit = g._best([district] if district else phrases, list(g.districts.values()), 90)
    subs = [s for s in g.subdistricts.values() if not d_hit or s.parent == d_hit[0].code]
    if tehsil:
        t_hit = g._best([tehsil], subs, 90)
    else:  # prefer a phrase other than the one that named the district ("Saidpur, Ghazipur")
        others = [p for p in phrases if not d_hit or p != d_hit[2]]
        t_hit = g._best(others, subs, 90) or g._best(phrases, subs, 90)
    if t_hit and not d_hit:
        d_hit = (g.district_of(t_hit[0]), t_hit[1], t_hit[2])

    used = {h[2] for h in (d_hit, t_hit) if h}
    sub_codes = [t_hit[0].code] if t_hit else ([s.code for s in subs] if d_hit else None)
    village_phrases = [p for p in phrases if p not in used and not any(p in u or u in p for u in used)] \
        if used else phrases
    candidates: dict[str, tuple[Unit, float]] = {}
    used_words = {w for u in used for w in u.split()}
    for phrase in village_phrases[:12]:
        # Everything the citizen said in that part, minus the words that named the district/tehsil.
        part = " ".join(w for w in part_of[phrase].split() if w not in used_words) or phrase
        for v, _ in g.search_villages(phrase, sub_codes, pin if not sub_codes else None, limit, threshold=85):
            # Score against the whole part, so one matching word of a longer name
            # ("सरैया" of "सरैया मलिक") is not taken to be the whole village.
            s = max(place_score(part, n) for n in (v.name, v.name_hi) if n)
            if v.code not in candidates or s > candidates[v.code][1]:
                candidates[v.code] = (v, s)
    ranked = sorted(candidates.values(), key=lambda t: -t[1])[:limit]

    if pin and ranked:  # prefer villages whose PIN matches what the citizen said
        ranked.sort(key=lambda t: (pin not in t[0].pins, -t[1]))
    confident = bool(ranked) and ranked[0][1] >= VILLAGE_CONFIDENT and         not (len(ranked) > 1 and ranked[1][1] >= ranked[0][1] - 3)
    village = ranked[0] if confident else None
    needs_choice = bool(ranked) and not confident
    if village and not t_hit:
        t_hit = (g.subdistricts[village[0].parent], village[1], "")
        d_hit = d_hit or (g.district_of(t_hit[0]), village[1], "")

    pin_info = None
    if pin:
        pin_villages = g.villages_by_pin.get(pin, [])
        pin_subs = {g.villages[c].parent for c in pin_villages}
        pin_info = {"pincode": pin, "known_in_lgd": bool(pin_villages),
                    "matches_tehsil": (t_hit[0].code in pin_subs) if t_hit and pin_villages else None}

    return {
        "query": text,
        "district": g.view(d_hit[0], d_hit[1]) if d_hit else None,
        "subdistrict": g.view(t_hit[0], t_hit[1]) if t_hit else None,
        "village": g.view(village[0], village[1]) if village else None,
        "village_candidates": [g.view(v, s) for v, s in ranked],
        "needs_choice": needs_choice,
        "pincode": pin_info,
        "note_hi": ("गाँव का नाम पक्का नहीं हुआ; नागरिक से विकल्पों में से चुनने को कहें, या जैसा बोला वैसा ही लिखें।"
                    if needs_choice else
                    "गाँव LGD सूची में नहीं मिला; तहसील और ज़िला सही हैं तो आगे बढ़ें।" if t_hit and not village else ""),
        "source": "LGD (lgdirectory.gov.in) via daily mirror; Hindi district/tehsil names from Kaagaz alias table",
    }


def pincode_lookup_lgd(pin: str) -> dict:
    """Offline PIN lookup from LGD: which tehsils/districts have villages with this PIN."""
    g = gazetteer()
    codes = g.villages_by_pin.get(pin, [])
    subs: dict[str, int] = {}
    for c in codes:
        subs[g.villages[c].parent] = subs.get(g.villages[c].parent, 0) + 1
    urban = [u for u in g.urban.values() if pin in u.pins]
    return {
        "pincode": pin, "found": bool(codes or urban), "village_count": len(codes),
        "subdistricts": [g.view(g.subdistricts[s]) | {"villages": n}
                         for s, n in sorted(subs.items(), key=lambda t: -t[1])],
        "urban_local_bodies": [{"code": u.code, "name_en": u.name, "name_hi": u.name_hi} for u in urban],
    }
