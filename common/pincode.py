"""PIN code validation: India Post PIN API (live, cached) with an offline LGD fallback.

Live: GET https://api.postalpincode.in/pincode/<pin> (no key; a community API, not run by
India Post, so every answer is cached to data/cache/pincode/<pin>.json). Offline or on error,
the LGD slice says which UP tehsils have villages with that PIN.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx

from .location import gazetteer, pincode_lookup_lgd, place_score
from .text import fold

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "cache" / "pincode"
API = "https://api.postalpincode.in/pincode/{pin}"
PIN_FORMAT = re.compile(r"^[1-9]\d{5}$")
UP_PIN_PREFIXES = ("20", "21", "22", "23", "24", "25", "26", "27", "28")  # UP postal circle


def _india_post(pin: str, timeout: float) -> dict | None:
    """Cached India Post answer, or None if unavailable."""
    path = CACHE / f"{pin}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8")) | {"cached": True}
    try:
        resp = httpx.get(API.format(pin=pin), timeout=timeout, headers={"User-Agent": "kaagaz-demo"})
        resp.raise_for_status()
        body = resp.json()
    except (httpx.HTTPError, ValueError):
        return None
    if not isinstance(body, list) or not body:
        return None
    item = body[0]
    offices = item.get("PostOffice") or []
    data = {
        "found": item.get("Status") == "Success" and bool(offices),
        "post_offices": [{"name": o.get("Name"), "branch_type": o.get("BranchType"), "block": o.get("Block"),
                          "district": o.get("District"), "state": o.get("State")} for o in offices],
    }
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return data | {"cached": False}


def validate_pincode(pin: str, district: str | None = None, offline: bool = False, timeout: float = 4.0) -> dict:
    """Check a PIN: format, existence, district/state, post offices; optionally that it fits `district`.

    `district` may be Hindi or English ("लखनऊ" / "Lucknow").
    """
    pin = re.sub(r"\s", "", str(pin or ""))
    if not PIN_FORMAT.match(pin):
        return {"pincode": pin, "valid": False, "reason": "format",
                "message_hi": "पिन कोड 6 अंकों का होता है और 0 से शुरू नहीं होता।",
                "message_en": "A PIN code has 6 digits and does not start with 0."}

    lgd = pincode_lookup_lgd(pin)
    post = None if offline else _india_post(pin, timeout)
    districts_post = sorted({o["district"] for o in (post or {}).get("post_offices", []) if o.get("district")})
    states_post = sorted({o["state"] for o in (post or {}).get("post_offices", []) if o.get("state")})
    districts_lgd = sorted({s["district"]["name_en"] for s in lgd["subdistricts"]})
    districts = districts_post or districts_lgd

    if post is not None:
        valid, source = post["found"], "india_post" + (" (cached)" if post.get("cached") else "")
    else:
        valid, source = lgd["found"] or None, "lgd_offline"  # None: unknown offline (may be outside UP)

    result = {
        "pincode": pin, "valid": valid, "source": source,
        "state": states_post[0] if len(states_post) == 1 else (states_post or ("Uttar Pradesh" if lgd["found"] else None)),
        "districts": districts, "in_up_circle": pin.startswith(UP_PIN_PREFIXES),
        "post_offices": [o["name"] for o in (post or {}).get("post_offices", [])][:15],
        "lgd_subdistricts": [{"code": s["code"], "name_en": s["name_en"], "name_hi": s["name_hi"],
                              "district": s["district"]["name_en"], "villages": s["villages"]}
                             for s in lgd["subdistricts"]],
    }
    wanted = None
    if district:
        g = gazetteer()
        key = fold(district).replace(" ", "")
        scored = [(100.0 if key in d.keys else max(place_score(district, n) for n in (d.name, d.name_hi) if n), d)
                  for d in g.districts.values()]
        score, best = max(scored, key=lambda t: t[0])
        if score >= 85:
            wanted = best
            result["district_checked"] = {"input": district, "lgd_district": best.name, "name_hi": best.name_hi}
            result["matches_district"] = any(place_score(d, best.name) >= 90 or any(
                fold(d).replace(" ", "") == k for k in best.keys) for d in districts) if districts else None
        else:
            result["district_checked"] = {"input": district, "lgd_district": None,
                                          "note": "not a district of Uttar Pradesh"}
            result["matches_district"] = None
    if valid is False:
        result |= {"message_hi": "यह पिन कोड नहीं मिला। कृपया दोबारा देखकर बताइए।",
                   "message_en": "This PIN code was not found. Please check it again."}
    elif result.get("matches_district") is False and wanted:
        result |= {"message_hi": f"यह पिन कोड {wanted.name_hi or wanted.name} ज़िले का नहीं लगता। पता दोबारा जाँच लीजिए।",
                   "message_en": f"This PIN does not seem to belong to {wanted.name}. Please check the address."}
    return result
