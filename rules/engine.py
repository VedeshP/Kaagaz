"""Rules engine: evaluates a RuleSpec against collected answers and document fields.

Pure functions, no I/O, so it is easy to test and reuse (mcp_server, agent, govapi).

Inputs:
  answers   {question_key: value}
  documents {doc_id: {field: value}}  (fields extracted from photos / pulled certificates)
Refs used in specs: "answers.<key>", "<doc_id>.<field>", or a one_of group id
("income_proof.name") which resolves to whichever member doc was supplied.

The engine decides; the LLM only explains. Every issue carries a stable `reason` key
(`<check type>:<refs>`) used for analytics and tests, plus Hindi/English fix texts.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime
from typing import Any

from pydantic import ValidationError
from rapidfuzz import fuzz

from common.spec import Check, Rule, RuleSpec
from common.text import (extract_pin, fold_address, fold_name, is_devanagari, norm_address,
                         norm_name, norm_value)

DEFAULT_FIELD = {"name_match": "name", "address_match": "address"}
DEFAULT_THRESHOLD = {"name_match": 90.0, "address_match": 80.0}
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d")

# Issue codes that only mean "not collected yet" (as opposed to a real problem).
COLLECTION_CODES = {"missing_answer", "missing_field", "missing_document"}


# ---------- helpers ----------

def _empty(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip()) or v == [] or v == {}


def parse_date(v: Any) -> date | None:
    if isinstance(v, date):
        return v
    s = str(v).strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    if re.fullmatch(r"\d{4}-\d{2}", s):  # "YYYY-MM" (salary slip period)
        return datetime.strptime(s + "-01", "%Y-%m-%d").date()
    return None


def _to_number(v: Any) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    return float(re.sub(r"[^\d.\-]", "", str(v)))


def initials_compatible(a: str, b: str) -> bool:
    """True if two names differ only by initials: 'ramesh k verma' ~ 'ramesh kumar verma'.

    Works across scripts (both sides are folded to Latin first) and tolerates small
    spelling differences in full tokens (verma / varma).
    """
    ta, tb = fold_name(a).split(), fold_name(b).split()
    if len(ta) != len(tb) or ta == tb:
        return False
    saw_initial = False
    for x, y in zip(ta, tb):
        if x == y:
            continue
        short, long_ = sorted((x, y), key=len)
        if len(short) <= 2 and long_.startswith(short[0]):
            saw_initial = True
        elif fuzz.ratio(x, y) < 80:
            return False
    return saw_initial


def names_conflict(a: Any, b: Any) -> bool:
    """True if two names with the same number of words have a clearly different word.

    A whole-string score hides this: "Suresh Kumar Verma" vs "Ramesh Kumar Verma" scores ~89.
    Words count as the same if equal, an initial of each other, or a spelling variant
    (ratio >= 80, e.g. verma / varma).
    """
    ta, tb = fold_name(a).split(), fold_name(b).split()
    if len(ta) != len(tb):
        return False
    for x, y in zip(ta, tb):
        short, long_ = sorted((x, y), key=len)
        if x == y or (len(short) <= 2 and long_.startswith(short[0])) or fuzz.ratio(x, y) >= 80:
            continue
        return True
    return False


def name_similarity(a: Any, b: Any) -> float:
    """0-100. Max of same-script and transliterated comparison (token order ignored)."""
    same = fuzz.token_sort_ratio(norm_name(a), norm_name(b))
    folded = fuzz.token_sort_ratio(fold_name(a), fold_name(b))
    return round(max(same, folded), 1)


def address_similarity(a: Any, b: Any) -> float:
    """0-100. token_set_ratio, so a short address contained in a longer one still matches."""
    same = fuzz.token_set_ratio(norm_address(a), norm_address(b))
    folded = fuzz.token_set_ratio(fold_address(a), fold_address(b))
    return round(max(same, folded), 1)


class Refs:
    """Resolves field refs, aware of one_of groups declared in the spec."""

    def __init__(self, spec: RuleSpec, answers: dict, documents: dict):
        self.answers, self.documents = answers, documents
        self.groups = {d.id: d.one_of for d in spec.required_docs if d.one_of}

    def doc_id(self, doc_id: str) -> str | None:
        """The supplied doc id for a doc or one_of group, or None."""
        if doc_id in self.documents:
            return doc_id
        return next((m for m in self.groups.get(doc_id, []) if m in self.documents), None)

    def doc(self, doc_id: str) -> dict:
        found = self.doc_id(doc_id)
        return (self.documents.get(found) or {}) if found else {}

    def has_doc(self, doc_id: str) -> bool:
        return self.doc_id(doc_id) is not None

    def get(self, ref: str, default_field: str = "name") -> Any:
        src, _, key = ref.partition(".")
        if src == "answers":
            return self.answers.get(key)
        return self.doc(src).get(key or default_field)

    def members(self, ref: str) -> list[str]:
        src = ref.partition(".")[0]
        if src == "answers":
            return []
        members = self.doc(src).get("members") or []
        if isinstance(members, str):
            members = re.split(r"[,;\n]", members)
        out = []
        for m in members:
            if isinstance(m, dict):
                out += [v for k in ("name", "name_hi") if (v := m.get(k))]
            else:
                out.append(str(m))
        return out


def _fmt(text: str, **values) -> str:
    return text.format_map(defaultdict(str, values)) if text else ""


def _issue(code: str, check: Check | None, message_en: str, reason: str,
           fmt: dict | None = None, severity: str | None = None, **details) -> dict:
    fmt = fmt or {}
    return {
        "code": code,
        "reason": reason,  # stable key used for analytics grouping and tests
        "severity": severity or (check.severity if check else "error"),
        "message_en": message_en,
        "fix_en": _fmt(check.fix_en, **fmt) if check else "",
        "fix_hi": _fmt(check.fix_hi, **fmt) if check else "",
        "details": details,
    }


# ---------- check implementations ----------

def _variants(ref: str, value: Any, refs: Refs, check: Check) -> list[Any]:
    """The value plus its Hindi sibling field (aadhaar.name_hi) and, optionally, doc members."""
    out = [value]
    if "." in ref and not ref.startswith("answers.") and not _empty(hi := refs.get(ref + "_hi")):
        out.append(hi)
    if check.match_any_member:
        out.extend(refs.members(ref))
    return out


def _similarity_check(check: Check, refs: Refs) -> list[dict]:
    field = DEFAULT_FIELD[check.type]
    threshold = check.threshold or DEFAULT_THRESHOLD[check.type]
    is_name = check.type == "name_match"
    score_fn = name_similarity if is_name else address_similarity
    docs = [r if "." in r else f"{r}.{field}" for r in check.docs]

    present = [(ref, v) for ref in docs if not _empty(v := refs.get(ref, field))]
    if len(present) < 2:
        return []  # nothing to compare; field_present / missing_document cover gaps
    (anchor_ref, anchor), issues = present[0], []
    for ref, value in present[1:]:
        pairs = [(a, b) for a in _variants(anchor_ref, anchor, refs, check)
                 for b in _variants(ref, value, refs, check)]
        # Prefer the best same-script pair; fall back to the best pair overall.
        scored = sorted(((score_fn(a, b), is_devanagari(a) == is_devanagari(b), a, b) for a, b in pairs),
                        key=lambda t: (t[0], t[1]), reverse=True)
        score, _, a, b = scored[0]

        # Addresses: a different PIN code is always a hard error.
        pin_a, pin_b = (extract_pin(a), extract_pin(b)) if not is_name else (None, None)
        pin_mismatch = bool(pin_a and pin_b and pin_a != pin_b)

        # allow_initials: "Ramesh K. Verma" vs "Ramesh Kumar Verma" is always reported (as a
        # warning), even above the threshold, because officers may still send it back.
        initials = is_name and check.allow_initials and any(initials_compatible(x, y) for x, y in pairs) \
            and not any(fold_name(x) == fold_name(y) for x, y in pairs)
        conflict = is_name and names_conflict(a, b)
        if score >= threshold and not initials and not pin_mismatch and not conflict:
            continue
        cross_script = is_devanagari(a) != is_devanagari(b)
        note = (" (differs only by initials)" if initials else
                f" (PIN {pin_a} vs {pin_b})" if pin_mismatch else "")
        label = "Name" if is_name else "Address"
        severity = "error" if pin_mismatch else ("warning" if initials else None)
        issues.append(_issue(
            check.type.replace("_match", "_mismatch"), check,
            f"{label} mismatch between {anchor_ref} ('{a}') and {ref} ('{b}'): "
            f"similarity {score} (threshold {threshold}){note}.",
            reason=f"{check.type}:{anchor_ref}~{ref}",
            fmt={"a": a, "b": b}, severity=severity,
            left=anchor_ref, left_value=a, right=ref, right_value=b, score=score,
            threshold=threshold, initials_only=initials, cross_script=cross_script,
            pin_mismatch=pin_mismatch,
        ))
    return issues


def _field_present(check: Check, refs: Refs) -> list[dict]:
    return [
        _issue("missing_field", check, f"Required detail '{ref}' is missing.",
               reason=f"missing_field:{ref}", field=ref)
        for ref in check.fields
        # A missing document is reported once as missing_document, not once per field.
        if _empty(refs.get(ref)) and (ref.startswith("answers.") or refs.has_doc(ref.partition(".")[0]))
    ]


def _field_equals(check: Check, refs: Refs) -> list[dict]:
    values = {ref: v for ref in check.fields if not _empty(v := refs.get(ref))}
    targets = {norm_value(v) for v in values.values()}
    if check.value is not None and values:
        targets.add(norm_value(check.value))
    if len(targets) <= 1:
        return []
    vals = list(values.values())
    return [_issue("field_mismatch", check, f"Values differ across {', '.join(values)}: {values}"
                   + (f" (expected {check.value!r})." if check.value is not None else "."),
                   reason=f"field_equals:{'~'.join(check.fields)}",
                   fmt={"a": vals[0], "b": vals[-1] if len(vals) > 1 else check.value},
                   values=values, expected=check.value)]


def _dob_match(check: Check, refs: Refs) -> list[dict]:
    values = {ref: v for ref in check.fields if not _empty(v := refs.get(ref))}
    if len(values) < 2:
        return []
    fulls, years, unknown = set(), set(), set()
    for v in values.values():
        s = str(v).strip()
        if re.fullmatch(r"\d{4}", s):
            years.add(int(s))
        elif d := parse_date(v):
            fulls.add(d)
        else:
            unknown.add(norm_value(v))
    all_years = years | {d.year for d in fulls}
    differ = len(fulls) > 1 or len(all_years) > 1 or len(unknown) > 1 or (unknown and (fulls or years))
    year_only = not differ and bool(years and fulls)  # one document shows only the year
    if not differ and not year_only:
        return []
    vals = list(values.values())
    message = (f"Only the birth year is shown on one document: {values}." if year_only
               else f"Dates differ across {', '.join(values)}: {values}.")
    return [_issue("dob_mismatch", check, message, reason=f"dob_match:{'~'.join(check.fields)}",
                   fmt={"a": vals[0], "b": vals[-1]}, severity="warning" if year_only else None,
                   values=values, year_only=year_only)]


def _doc_recency(check: Check, refs: Refs, today: date) -> list[dict]:
    raw = refs.get(check.field or "")
    if _empty(raw) or check.max_age_days is None:
        return []
    d = parse_date(raw)
    if d is None:
        return [_issue("unreadable_date", check, f"Could not read a date from {check.field} ('{raw}').",
                       reason=f"unreadable_date:{check.field}", field=check.field, value=raw)]
    age = (today - d).days
    if age <= check.max_age_days:
        return []
    return [_issue("stale_document", check,
                   f"{check.field} is {age} days old (limit {check.max_age_days}).",
                   reason=f"doc_recency:{check.field}", fmt={"date": raw},
                   field=check.field, date=raw, age_days=age, max_age_days=check.max_age_days)]


def _value_range(check: Check, refs: Refs) -> list[dict]:
    a, b = refs.get(check.field or ""), refs.get(check.compare_to or "")
    if _empty(a) or _empty(b):
        return []
    try:
        x, y = _to_number(a), _to_number(b)
    except ValueError:
        return []
    diff_pct = abs(x - y) / max(abs(y), 1) * 100
    if diff_pct <= check.tolerance_pct:
        return []
    return [_issue("value_out_of_range", check,
                   f"{check.field} ({a}) differs from {check.compare_to} ({b}) by {diff_pct:.0f}% "
                   f"(tolerance {check.tolerance_pct}%).",
                   reason=f"value_range:{check.field}~{check.compare_to}", fmt={"a": a, "b": b},
                   left=check.field, left_value=a, right=check.compare_to, right_value=b,
                   diff_pct=round(diff_pct, 1))]


def run_check(check: Check, refs: Refs, today: date) -> list[dict]:
    match check.type:
        case "name_match" | "address_match":
            return _similarity_check(check, refs)
        case "field_present":
            return _field_present(check, refs)
        case "field_equals":
            return _field_equals(check, refs)
        case "dob_match":
            return _dob_match(check, refs)
        case "doc_recency":
            return _doc_recency(check, refs, today)
        case "value_range":
            return _value_range(check, refs)
    return []


def all_checks(spec: RuleSpec) -> list[Check]:
    """spec.checks plus every extra_check whose type this engine supports."""
    checks = list(spec.checks)
    for raw in spec.extra_checks:
        try:
            checks.append(Check.model_validate(raw))
        except ValidationError:
            pass  # unknown type: ignored until the engine learns it
    return checks


# ---------- eligibility ----------

_TRUE_WORDS = {"true", "yes", "y", "haan", "ha", "han", "हाँ", "हां", "हा", "1"}


def _coerce(actual: Any, expected: Any) -> Any:
    if isinstance(expected, bool):
        if isinstance(actual, str):
            return actual.strip().casefold() in _TRUE_WORDS
        return bool(actual)
    if isinstance(expected, (int, float)) and not isinstance(actual, (int, float)):
        return _to_number(actual)
    if isinstance(expected, list) and isinstance(actual, str):
        return actual.strip().casefold()
    if isinstance(expected, str) and isinstance(actual, str):
        return actual.strip().casefold()
    return actual


def _expected(value: Any) -> Any:
    if isinstance(value, list):
        return [v.strip().casefold() if isinstance(v, str) else v for v in value]
    if isinstance(value, str):
        return value.strip().casefold()
    return value


OPS = {
    "<=": lambda a, b: a <= b, "<": lambda a, b: a < b,
    ">=": lambda a, b: a >= b, ">": lambda a, b: a > b,
    "==": lambda a, b: a == b, "!=": lambda a, b: a != b,
    "in": lambda a, b: a in b, "not_in": lambda a, b: a not in b,
}


def _rule_view(rule: Rule) -> dict:
    return rule.model_dump(include={"field", "op", "value", "severity", "message_en", "message_hi"})


def evaluate_eligibility(spec: RuleSpec, answers: dict, documents: dict | None = None) -> dict:
    """{"eligible": True | False | None, "failed": [...], "warnings": [...], "unknown": [...]}.

    eligible is None when no error rule failed but some inputs are still unknown.
    Warning rules are reported but never make the citizen ineligible.
    """
    refs = Refs(spec, answers or {}, documents or {})
    failed, warnings, unknown = [], [], []
    for rule in spec.eligibility:
        actual = refs.get(rule.field if "." in rule.field else f"answers.{rule.field}")
        if _empty(actual):
            if rule.severity == "error":
                unknown.append(rule.field)
            continue
        try:
            passed = OPS[rule.op](_coerce(actual, rule.value), _expected(rule.value))
        except (TypeError, ValueError):
            passed = False
        if not passed:
            (failed if rule.severity == "error" else warnings).append(_rule_view(rule) | {"actual": actual})
    eligible = False if failed else (None if unknown else True)
    return {"eligible": eligible, "failed": failed, "warnings": warnings, "unknown": unknown}


# ---------- precheck ----------

def precheck(spec: RuleSpec, answers: dict, documents: dict,
             prerequisite_refs: dict | None = None, today: date | None = None) -> dict:
    """Run every check in the spec. `ok` is True when there are no error-severity issues.

    Issues are ordered by priority: prerequisites, eligibility, real problems (errors first),
    then items still to collect.
    """
    answers, documents = answers or {}, documents or {}
    prerequisite_refs, today = prerequisite_refs or {}, today or date.today()
    refs = Refs(spec, answers, documents)
    checks = all_checks(spec)
    issues = []

    for q in spec.questions:
        if q.required and _empty(answers.get(q.key)):
            issues.append(_issue("missing_answer", None, f"Question '{q.key}' is not answered yet.",
                                 reason=f"missing_answer:{q.key}", key=q.key,
                                 ask_en=q.ask_en, ask_hi=q.ask_hi))

    # A prerequisite is satisfied by a verified certificate ref or by its document being present.
    missing_pre = {p for p in spec.prerequisites
                   if _empty(prerequisite_refs.get(p)) and not refs.has_doc(p)}
    blockers = {c.blocks_on_prerequisite: c for c in checks if c.blocks_on_prerequisite}
    for pre in spec.prerequisites:
        if pre in missing_pre:
            issues.append(_issue(
                "missing_prerequisite", blockers.get(pre),
                f"Prerequisite service '{pre}' must be completed first. Apply for it, or give its "
                f"ApplicationNo and CertificateID in prerequisite_refs.",
                reason=f"prerequisite_missing:{pre}", severity="error", prerequisite=pre))

    for doc in spec.required_docs:
        if not doc.optional and doc.id not in missing_pre and not refs.has_doc(doc.id):
            accepted = doc.one_of or [doc.id]
            issues.append(_issue("missing_document", None,
                                 f"Document '{doc.id}' is missing (accepted: {', '.join(accepted)}).",
                                 reason=f"missing_document:{doc.id}", document=doc.id,
                                 name_en=doc.name_en, name_hi=doc.name_hi))

    for check in checks:
        if check.blocks_on_prerequisite not in missing_pre:  # already reported once above
            issues.extend(run_check(check, refs, today))

    eligibility = evaluate_eligibility(spec, answers, documents)
    for rule in eligibility["failed"] + eligibility["warnings"]:
        issues.append({
            "code": "not_eligible", "reason": f"not_eligible:{rule['field']}", "severity": rule["severity"],
            "message_en": rule["message_en"] or f"Eligibility rule failed: {rule['field']} {rule['op']} {rule['value']}",
            "fix_en": rule["message_en"], "fix_hi": rule.get("message_hi", ""), "details": rule,
        })

    def priority(i: dict) -> tuple:
        group = {"missing_prerequisite": 0, "not_eligible": 1}.get(i["code"], 3 if i["code"] in COLLECTION_CODES else 2)
        return group, i["severity"] != "error"

    issues.sort(key=priority)
    return {
        "service_id": spec.id,
        "ok": not any(i["severity"] == "error" for i in issues),
        "errors": sum(i["severity"] == "error" for i in issues),
        "warnings": sum(i["severity"] == "warning" for i in issues),
        "issues": issues,
        "eligibility": eligibility,
    }
