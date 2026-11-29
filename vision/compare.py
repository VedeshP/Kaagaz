"""compare_documents: deterministic cross-document comparison (no AI).

Compares names, addresses, dates of birth and income across extracted documents and what
the citizen said, and gives each pair a verdict: match / minor_variant / mismatch.
Service-specific rules still come from `<service>__precheck`; this is the generic
"what differs between your papers" view the agent can explain right after the uploads.
"""

from __future__ import annotations

from itertools import combinations
from typing import Any

from common.text import extract_pin, fold_name, is_devanagari
from rules.engine import address_similarity, initials_compatible, name_similarity, names_conflict, parse_date

# (doc_id, field) pairs that hold the applicant's own name / address / DOB, in priority order.
NAME_REFS = [("declared", "applicant_name"), ("aadhaar", "name"), ("ration_card", "head_name"),
             ("salary_slip", "name"), ("self_declaration", "name"), ("income_certificate", "name"),
             ("bank_passbook", "account_holder"), ("death_certificate", "spouse_name")]
ADDRESS_REFS = [("declared", "address_line"), ("aadhaar", "address"), ("ration_card", "address"),
                ("self_declaration", "address")]
DOB_REFS = [("declared", "dob"), ("aadhaar", "dob")]
INCOME_REFS = [("declared", "annual_income"), ("salary_slip", "annual_income"),
               ("self_declaration", "annual_income"), ("income_certificate", "annual_income")]
INCOME_TOLERANCE_PCT = 15

REASON_HI = {
    "initials": "एक कागज़ में नाम का सिर्फ़ पहला अक्षर (जैसे 'के.') लिखा है",
    "spelling": "नाम की स्पेलिंग थोड़ी अलग है",
    "different_name": "नाम अलग है",
    "pin": "पिन कोड अलग है",
    "address_text": "पते में अंतर है",
    "year_only": "एक कागज़ में सिर्फ़ जन्म का साल लिखा है",
    "different_date": "जन्म तिथि अलग है",
    "income": "आय की रकम अलग है",
}


def _values(docs: dict, doc_id: str, field: str) -> list[str]:
    d = docs.get(doc_id) or {}
    out = [d.get(field)]
    if doc_id != "declared":
        out.append(d.get(f"{field}_hi"))
    return [str(v) for v in out if v not in (None, "")]


def compare_names(a: list[str], b: list[str]) -> dict:
    pairs = [(x, y) for x in a for y in b]
    # Prefer same-script pairs, then the highest score.
    x, y = max(pairs, key=lambda p: (name_similarity(*p), is_devanagari(p[0]) == is_devanagari(p[1])))
    score = name_similarity(x, y)
    if any(fold_name(p) == fold_name(q) for p, q in pairs):
        return {"verdict": "match", "reason": None, "score": 100.0, "left_value": x, "right_value": y}
    if any(initials_compatible(p, q) for p, q in pairs):
        return {"verdict": "minor_variant", "reason": "initials", "score": score, "left_value": x, "right_value": y}
    if names_conflict(x, y):  # a clearly different word (Suresh / Ramesh), whatever the overall score
        return {"verdict": "mismatch", "reason": "different_name", "score": score, "left_value": x, "right_value": y}
    if score >= 90:
        return {"verdict": "match", "reason": None, "score": score, "left_value": x, "right_value": y}
    verdict, reason = ("minor_variant", "spelling") if score >= 85 else ("mismatch", "different_name")
    return {"verdict": verdict, "reason": reason, "score": score, "left_value": x, "right_value": y}


def compare_addresses(a: str, b: str) -> dict:
    pa, pb = extract_pin(a), extract_pin(b)
    score = address_similarity(a, b)
    if pa and pb and pa != pb:
        verdict, reason = "mismatch", "pin"
    elif score >= 90:
        verdict, reason = "match", None
    elif score >= 75:
        verdict, reason = "minor_variant", "address_text"
    else:
        verdict, reason = "mismatch", "address_text"
    return {"verdict": verdict, "reason": reason, "score": score, "left_value": a, "right_value": b,
            "pins": [pa, pb]}


def compare_dates(a: str, b: str) -> dict:
    ya = a.strip() if len(a.strip()) == 4 and a.strip().isdigit() else None
    yb = b.strip() if len(b.strip()) == 4 and b.strip().isdigit() else None
    da, db = parse_date(a), parse_date(b)
    if da and db:
        ok = da == db
        return {"verdict": "match" if ok else "mismatch", "reason": None if ok else "different_date",
                "left_value": a, "right_value": b}
    if (ya and db and int(ya) == db.year) or (yb and da and int(yb) == da.year) or (ya and ya == yb):
        return {"verdict": "minor_variant" if not (ya and yb) else "match",
                "reason": "year_only" if not (ya and yb) else None, "left_value": a, "right_value": b}
    return {"verdict": "mismatch", "reason": "different_date", "left_value": a, "right_value": b}


def _number(v: Any) -> float | None:
    try:
        return float(str(v).replace(",", "").replace("₹", "").strip())
    except ValueError:
        return None


def compare_documents(documents: dict[str, dict], declared: dict | None = None) -> dict:
    """Pairwise comparison of the applicant's details across documents and spoken answers."""
    docs = {k: v or {} for k, v in (documents or {}).items()} | {"declared": declared or {}}
    results: list[dict] = []

    def add(kind: str, left: tuple[str, str], right: tuple[str, str], outcome: dict) -> None:
        results.append({"kind": kind, "left": f"{left[0]}.{left[1]}", "right": f"{right[0]}.{right[1]}", **outcome,
                        "reason_hi": REASON_HI.get(outcome.get("reason") or "", "")})

    names = [(r, v) for r in NAME_REFS if (v := _values(docs, *r))]
    for (ra, va), (rb, vb) in combinations(names, 2):
        if "death_certificate" in (ra[0], rb[0]) and "declared" in (ra[0], rb[0]):
            continue  # the spoken name is compared with the ID; one pair through the death certificate is enough
        add("name", ra, rb, compare_names(va, vb))

    addresses = [(r, v[0]) for r in ADDRESS_REFS if (v := _values(docs, *r))]
    for (ra, va), (rb, vb) in combinations(addresses, 2):
        outcome = compare_addresses(va, vb)
        if ra[0] == "declared" and outcome["reason"] == "address_text" and outcome["score"] >= 70:
            outcome |= {"verdict": "match", "reason": None}  # spoken addresses are short; contained is fine
        add("address", ra, rb, outcome)

    dobs = [(r, v[0]) for r in DOB_REFS if (v := _values(docs, *r))]
    for (ra, va), (rb, vb) in combinations(dobs, 2):
        add("dob", ra, rb, compare_dates(va, vb))

    incomes = [(r, n) for r in INCOME_REFS if (v := _values(docs, *r)) and (n := _number(v[0])) is not None]
    for (ra, va), (rb, vb) in combinations(incomes, 2):
        diff = abs(va - vb) / max(vb, 1) * 100
        add("income", ra, rb, {"verdict": "match" if diff <= INCOME_TOLERANCE_PCT else "minor_variant",
                               "reason": None if diff <= INCOME_TOLERANCE_PCT else "income",
                               "left_value": va, "right_value": vb, "diff_pct": round(diff, 1)})

    # Is the applicant one of the ration card members?
    on_card = None
    applicant = _values(docs, "aadhaar", "name") or _values(docs, "declared", "applicant_name")
    members = (docs.get("ration_card") or {}).get("members") or []
    if applicant and members:
        member_names = [str(n) for m in members for n in ((m.get("name"), m.get("name_hi")) if isinstance(m, dict)
                                                          else (m,)) if n]
        on_card = any(compare_names(applicant, [n])["verdict"] != "mismatch" for n in member_names)

    summary = {v: sum(r["verdict"] == v for r in results) for v in ("match", "minor_variant", "mismatch")}
    return {
        "pairs": results, "summary": summary,
        "consistent": summary["mismatch"] == 0 and on_card is not False,
        "applicant_on_ration_card": on_card,
        "note": "Verdicts are deterministic (no AI). Run <service>__precheck for the service's own rules.",
    }
