"""Unit tests for each check type, eligibility, prerequisites and the spec model."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from common.masking import mask, mask_text
from common.spec import RuleSpec, parse_spec
from common.text import extract_pin, fold_name
from rules.engine import (evaluate_eligibility, initials_compatible, name_similarity, parse_date,
                          precheck)
from rules.services import next_questions, required_documents, resolve_prerequisites

TODAY = date(2026, 11, 29)


def spec_with(checks=(), eligibility=(), docs=None, questions=(), prerequisites=()):
    return RuleSpec.model_validate({
        "id": "test_service", "name": "Test", "questions": list(questions), "prerequisites": list(prerequisites),
        "required_docs": docs if docs is not None else [
            {"id": "aadhaar"}, {"id": "ration_card"},
            {"id": "income_proof", "one_of": ["salary_slip", "self_declaration"]},
            {"id": "salary_slip", "optional": True}, {"id": "self_declaration", "optional": True}],
        "checks": list(checks), "eligibility": list(eligibility),
    })


def reasons(result, code=None):
    return [i for i in result["issues"] if code is None or i["code"] == code]


# ---------- text / transliteration ----------

@pytest.mark.parametrize("a,b", [
    ("Ramesh Kumar Verma", "रमेश कुमार वर्मा"),
    ("Shanti Devi", "शांति देवी"),
    ("Smt. Shanti Devi", "श्रीमती शांति देवी"),
    ("Anil Kumar Yadav", "अनिल कुमार यादव"),
])
def test_cross_script_names_match(a, b):
    assert name_similarity(a, b) >= 90


@pytest.mark.parametrize("a,b", [("Ramesh Kumar Verma", "Ramesh K. Verma"),
                                 ("Ramesh Kumar Verma", "रमेश के. वर्मा"),
                                 ("R. K. Verma", "Ramesh Kumar Verma")])
def test_initials_detected(a, b):
    assert initials_compatible(a, b)


def test_different_people_are_not_initials():
    assert not initials_compatible("Suresh Verma", "Ramesh Verma")
    assert name_similarity("Suresh Verma", "Ramesh Verma") < 90


def test_honorifics_ignored():
    assert fold_name("Shri Ramesh Verma") == fold_name("Ramesh Verma")


def test_pin_extraction():
    assert extract_pin("Village X, Lucknow, Uttar Pradesh - 226301") == "226301"
    assert extract_pin("no pin here 12345") is None


def test_masking():
    assert mask_text("ID 1234 5678 9012") == "ID XXXX XXXX 9012"
    assert mask_text("A/c 123456789012345") == "A/c XXXXXXXXXXX2345"
    assert mask({"x": ["123412341234"]}) == {"x": ["XXXX XXXX 1234"]}


def test_parse_date_formats():
    for s in ("2026-05-01", "01/05/2026", "01-05-2026", "01.05.2026"):
        assert parse_date(s) == date(2026, 5, 1)
    assert parse_date("2026-05") == date(2026, 5, 1)
    assert parse_date("not a date") is None


# ---------- checks ----------

def test_name_match_error_and_fix_placeholders():
    spec = spec_with(checks=[{"type": "name_match", "docs": ["aadhaar.name", "ration_card.head_name"],
                              "fix_en": "{a} vs {b}", "fix_hi": "{a} / {b}"}])
    r = precheck(spec, {}, {"aadhaar": {"name": "Ramesh Verma"}, "ration_card": {"head_name": "Suresh Verma"},
                            "salary_slip": {}}, today=TODAY)
    issue = reasons(r, "name_mismatch")[0]
    assert issue["severity"] == "error" and issue["fix_en"] == "Ramesh Verma vs Suresh Verma"
    assert issue["reason"] == "name_match:aadhaar.name~ration_card.head_name"
    assert r["ok"] is False


def test_name_match_initials_is_warning_even_above_threshold():
    spec = spec_with(checks=[{"type": "name_match", "docs": ["aadhaar", "ration_card.head_name"],
                              "threshold": 50, "allow_initials": True}])
    r = precheck(spec, {}, {"aadhaar": {"name": "Ramesh Kumar Verma"},
                            "ration_card": {"head_name": "Ramesh K. Verma"}, "salary_slip": {}}, today=TODAY)
    issue = reasons(r, "name_mismatch")[0]
    assert issue["severity"] == "warning" and issue["details"]["initials_only"]
    assert r["ok"] is True


def test_name_match_uses_hindi_sibling_and_members():
    spec = spec_with(checks=[{"type": "name_match", "docs": ["aadhaar.name", "ration_card.head_name"],
                              "match_any_member": True}])
    docs = {"aadhaar": {"name": "Ankit Verma"},
            "ration_card": {"head_name": "Ramesh Verma", "members": [{"name": "अंकित वर्मा"}]}, "salary_slip": {}}
    assert not reasons(precheck(spec, {}, docs, today=TODAY), "name_mismatch")


def test_address_different_pin_is_error():
    spec = spec_with(checks=[{"type": "address_match", "docs": ["aadhaar.address", "ration_card.address"],
                              "severity": "warning"}])
    docs = {"aadhaar": {"address": "House 7, Hariharpur, Lucknow - 226301"},
            "ration_card": {"address": "House 7, Hariharpur, Lucknow - 226302"}, "salary_slip": {}}
    issue = reasons(precheck(spec, {}, docs, today=TODAY), "address_mismatch")[0]
    assert issue["severity"] == "error" and issue["details"]["pin_mismatch"]


def test_address_contained_in_longer_one_matches():
    spec = spec_with(checks=[{"type": "address_match", "docs": ["answers.addr", "aadhaar.address"]}])
    r = precheck(spec, {"addr": "House 7, Hariharpur"},
                 {"aadhaar": {"address": "House 7, Hariharpur, Tehsil Mohanlalganj, Lucknow - 226301"},
                  "ration_card": {}, "salary_slip": {}}, today=TODAY)
    assert not reasons(r, "address_mismatch")


def test_doc_recency_with_one_of_group_and_months_alias():
    spec = spec_with(checks=[{"type": "doc_recency", "refs": ["income_proof.date"], "max_age_months": 6,
                              "fix_hi": "पुराना ({date})"}])
    old = precheck(spec, {}, {"aadhaar": {}, "ration_card": {}, "salary_slip": {"date": "2026-03-01"}}, today=TODAY)
    issue = reasons(old, "stale_document")[0]
    assert issue["fix_hi"] == "पुराना (2026-03-01)" and issue["details"]["age_days"] > 180
    fresh = precheck(spec, {}, {"aadhaar": {}, "ration_card": {}, "self_declaration": {"date": "2026-11-01"}},
                     today=TODAY)
    assert not reasons(fresh, "stale_document")


def test_doc_recency_unreadable_date():
    spec = spec_with(checks=[{"type": "doc_recency", "field": "income_proof.date", "max_age_days": 90}])
    r = precheck(spec, {}, {"aadhaar": {}, "ration_card": {}, "salary_slip": {"date": "smudged"}}, today=TODAY)
    assert reasons(r, "unreadable_date")


def test_value_range():
    spec = spec_with(checks=[{"type": "value_range", "refs": ["answers.annual_income", "income_proof.annual_income"],
                              "tolerance_pct": 15, "severity": "warning"}])
    docs = {"aadhaar": {}, "ration_card": {}, "salary_slip": {"annual_income": "₹1,20,000"}}
    assert reasons(precheck(spec, {"annual_income": 180000}, docs, today=TODAY), "value_out_of_range")
    assert not reasons(precheck(spec, {"annual_income": 125000}, docs, today=TODAY), "value_out_of_range")


def test_dob_match_full_mismatch_and_year_only():
    spec = spec_with(checks=[{"type": "dob_match", "fields": ["answers.dob", "aadhaar.dob"]}])
    docs = {"ration_card": {}, "salary_slip": {}}
    assert not reasons(precheck(spec, {"dob": "05/09/1979"}, docs | {"aadhaar": {"dob": "1979-09-05"}}, today=TODAY),
                       "dob_mismatch")
    bad = reasons(precheck(spec, {"dob": "1980-09-05"}, docs | {"aadhaar": {"dob": "1979-09-05"}}, today=TODAY),
                  "dob_mismatch")
    assert bad and bad[0]["severity"] == "error"
    year = reasons(precheck(spec, {"dob": "1979-09-05"}, docs | {"aadhaar": {"dob": "1979"}}, today=TODAY),
                   "dob_mismatch")
    assert year and year[0]["severity"] == "warning" and year[0]["details"]["year_only"]


def test_field_present_reports_fields_of_supplied_docs_only():
    spec = spec_with(checks=[{"type": "field_present", "fields": ["aadhaar.name", "ration_card.address", "answers.mobile"]}])
    r = precheck(spec, {}, {"aadhaar": {"name": ""}, "salary_slip": {}}, today=TODAY)
    missing = {i["details"]["field"] for i in reasons(r, "missing_field")}
    assert missing == {"aadhaar.name", "answers.mobile"}
    assert {i["details"]["document"] for i in reasons(r, "missing_document")} == {"ration_card"}


def test_field_equals():
    spec = spec_with(checks=[{"type": "field_equals", "fields": ["aadhaar.state"], "value": "Uttar Pradesh"}])
    r = precheck(spec, {}, {"aadhaar": {"state": "Bihar"}, "ration_card": {}, "salary_slip": {}}, today=TODAY)
    assert reasons(r, "field_mismatch")


def test_missing_answers_and_documents():
    spec = spec_with(questions=[{"key": "name", "ask_hi": "नाम?"}, {"key": "pin", "required": False}])
    r = precheck(spec, {}, {}, today=TODAY)
    assert [i["details"]["key"] for i in reasons(r, "missing_answer")] == ["name"]
    assert {i["details"]["document"] for i in reasons(r, "missing_document")} == {"aadhaar", "ration_card", "income_proof"}


def test_unknown_extra_check_is_skipped():
    spec = RuleSpec.model_validate({"id": "x", "name": "X", "extra_checks": [{"type": "face_match"}]})
    assert precheck(spec, {}, {}, today=TODAY)["ok"]


# ---------- eligibility ----------

ELIG = [
    {"field": "age", "op": ">=", "value": 18, "severity": "block", "message_hi": "18+"},
    {"field": "annual_income", "op": "<", "value": 200000},
    {"field": "remarried", "op": "==", "value": False},
    {"field": "area_type", "op": "in", "value": ["Rural", "Urban"]},
    {"field": "children_support", "op": "==", "value": False, "severity": "warn"},
]


def test_eligibility_pass_fail_unknown():
    spec = spec_with(eligibility=ELIG)
    ok = evaluate_eligibility(spec, {"age": "45", "annual_income": "₹96,000", "remarried": "नहीं",
                                     "area_type": "rural", "children_support": True})
    assert ok["eligible"] is True and [w["field"] for w in ok["warnings"]] == ["children_support"]
    bad = evaluate_eligibility(spec, {"age": 45, "annual_income": 260000, "remarried": "हाँ", "area_type": "rural"})
    assert bad["eligible"] is False and {f["field"] for f in bad["failed"]} == {"annual_income", "remarried"}
    partial = evaluate_eligibility(spec, {"age": 45})
    assert partial["eligible"] is None and "annual_income" in partial["unknown"]


def test_not_eligible_issue_comes_before_document_problems():
    spec = spec_with(eligibility=ELIG[:2],
                     checks=[{"type": "name_match", "docs": ["aadhaar.name", "ration_card.head_name"]}])
    r = precheck(spec, {"age": 45, "annual_income": 260000},
                 {"aadhaar": {"name": "A B"}, "ration_card": {"head_name": "X Y"}, "salary_slip": {}}, today=TODAY)
    codes = [i["code"] for i in r["issues"]]
    assert codes.index("not_eligible") < codes.index("name_mismatch")


# ---------- prerequisites ----------

def test_prerequisite_missing_then_satisfied(specs):
    widow = specs["widow_pension"]
    r = precheck(widow, {}, {}, today=TODAY)
    assert reasons(r, "missing_prerequisite")[0]["reason"] == "prerequisite_missing:income_certificate"
    r2 = precheck(widow, {}, {}, prerequisite_refs={"income_certificate": {"ApplicationNo": "A", "CertificateID": "B"}},
                  today=TODAY)
    assert not reasons(r2, "missing_prerequisite")


def test_resolve_prerequisites(specs):
    chain = resolve_prerequisites("widow_pension", specs)
    assert [s["service_id"] for s in chain["steps"]] == ["income_certificate", "widow_pension"]
    assert chain["first"] == "income_certificate"
    held = resolve_prerequisites("widow_pension", specs, held=["income_certificate"])
    assert [s["service_id"] for s in held["steps"]] == ["widow_pension"]
    only = {"widow_pension": specs["widow_pension"]}
    assert resolve_prerequisites("widow_pension", only)["unavailable"] == ["income_certificate"]


def test_prerequisite_cycle_detected():
    a = RuleSpec.model_validate({"id": "a", "name": "A", "prerequisites": ["b"]})
    b = RuleSpec.model_validate({"id": "b", "name": "B", "prerequisites": ["a"]})
    with pytest.raises(ValueError):
        resolve_prerequisites("a", {"a": a, "b": b})


# ---------- service helpers ----------

def test_next_questions(specs):
    spec = specs["income_certificate"]
    first = next_questions(spec, [])
    assert first["next"][0]["key"] == "applicant_name" and not first["done"]
    all_required = [q.key for q in spec.questions if q.required]
    assert next_questions(spec, all_required)["done"]


def test_required_documents_groups_alternatives(specs):
    docs = required_documents(specs["income_certificate"])
    ids = [d["id"] for d in docs]
    assert "income_proof" in ids and "salary_slip" not in ids
    proof = next(d for d in docs if d["id"] == "income_proof")
    assert [m["id"] for m in proof["one_of"]] == ["salary_slip", "self_declaration"]


# ---------- spec model ----------

def test_master_plan_style_spec_validates():
    spec = parse_spec("""
id: plan_style
name_en: Plan Style
name_hi: नमूना
questions:
  - {key: purpose, type: choice, choices: [a, b], ask_hi: "?"}
  - {key: remarried, type: bool}
required_docs:
  - {id: aadhaar, fields: [name]}
  - {id: ration_card, fields: [head_name]}
checks:
  - {type: name_match, refs: [aadhaar.name, ration_card.head_name], threshold: 90, severity: error}
  - {type: doc_recency, refs: [aadhaar.date], max_age_months: 6}
  - {type: value_range, refs: [answers.x, aadhaar.y], tolerance_pct: 15}
eligibility:
  - {field: age, op: ">=", value: 18, severity: block}
form_fields:
  - {key: name, label_hi: नाम, source: "doc:aadhaar.name"}
""")
    assert spec.name == "Plan Style" and spec.questions[0].options == ["a", "b"]
    assert spec.questions[1].type == "boolean"
    assert spec.checks[0].docs == ["aadhaar.name", "ration_card.head_name"]
    assert spec.checks[1].max_age_days == 180
    assert spec.checks[2].compare_to == "aadhaar.y"
    assert spec.eligibility[0].severity == "error"


@pytest.mark.parametrize("bad", [
    {"id": "Bad-Id", "name": "x"},
    {"id": "x"},
    {"id": "x", "name": "x", "checks": [{"type": "name_match", "docs": ["a.name"]}]},
    {"id": "x", "name": "x", "checks": [{"type": "teleport"}]},
    {"id": "x", "name": "x", "questions": [{"key": "a"}, {"key": "a"}]},
    {"id": "x", "name": "x", "prerequisites": ["x"]},
])
def test_invalid_specs_rejected(bad):
    with pytest.raises(ValidationError):
        RuleSpec.model_validate(bad)


def test_one_different_word_is_a_mismatch_even_above_threshold():
    """'Suresh Kumar Verma' vs 'Ramesh Kumar Verma' scores ~89 as a whole string."""
    spec = spec_with(checks=[{"type": "name_match", "docs": ["aadhaar.name", "ration_card.head_name"],
                              "threshold": 85, "severity": "warning"}])
    r = precheck(spec, {}, {"aadhaar": {"name": "Ramesh Kumar Verma"},
                            "ration_card": {"head_name": "Suresh Kumar Verma"}, "salary_slip": {}}, today=TODAY)
    assert reasons(r, "name_mismatch")
    ok = precheck(spec, {}, {"aadhaar": {"name": "Ramesh Kumar Verma"},
                             "ration_card": {"head_name": "रमेश कुमार वर्मा"}, "salary_slip": {}}, today=TODAY)
    assert not reasons(ok, "name_mismatch")


def test_required_documents_widow_pension_undeclared_alternative_and_shared_doc(specs):
    docs = {d["id"]: d for d in required_documents(specs["widow_pension"])}
    assert "aadhaar" in docs  # required on its own, even though it is also an age-proof alternative
    alternatives = [m["id"] for m in docs["age_proof"]["one_of"]]
    assert alternatives == ["aadhaar", "birth_certificate", "school_certificate"]
