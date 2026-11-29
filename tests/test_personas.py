"""Precheck each fictional persona using document ground truth (no servers, no AI).

Answers come from data/personas.json, document fields from the clean images in
data/documents/index.json. The check-derived issue reasons (mismatches, stale proof,
prerequisites) must equal each persona's expected_flags.
"""

from __future__ import annotations

from datetime import date

import pytest

from rules.engine import COLLECTION_CODES, precheck

from .conftest import DOC_INDEX, PERSONAS, TODAY

GENDER = {"M": "male", "F": "female", "T": "transgender"}


def documents_for(persona_id: str, variant: str = "clean") -> dict:
    docs = {img["spec_doc_id"]: img["fields"] for img in DOC_INDEX["images"]
            if img["persona_id"] == persona_id and img["variant"] == "clean"}
    if variant != "clean":
        docs |= {img["spec_doc_id"]: img["fields"] for img in DOC_INDEX["images"]
                 if img["persona_id"] == persona_id and img["variant"] == variant}
    return docs


def answers_for(p: dict) -> dict:
    addr = p["address"]
    dob = date.fromisoformat(p["dob"])
    answers = {
        "applicant_name": p["name_en"],
        "father_or_husband_name": p["father_or_husband_name_en"],
        "mother_name": p.get("mother_name_en"),
        "gender": GENDER.get(p["gender"], p["gender"]),
        "dob": p["dob"],
        "age": TODAY.year - dob.year - ((TODAY.month, TODAY.day) < (dob.month, dob.day)),
        "district": addr["district_en"].removeprefix("District "),
        "tehsil": addr["tehsil_en"].removeprefix("Tehsil "),
        "area_type": p["area_type"],
        "address_line": f"{addr['house_en']}, {addr['village_en']}",
        "pin": addr["pin"],
        "income_source": p["income_source"],
        "annual_income": p["annual_income_inr"],
        "purpose": "pension" if p["target_service"] == "widow_pension" else "scholarship",
        "mobile": p["mobile"],
    }
    if p["target_service"] == "widow_pension":
        answers |= {
            "husband_name": p["husband_name_en"],
            "husband_death_date": p["husband_date_of_death"],
            "remarried": p["remarried"],
            "other_pension": p["receives_other_pension"],
            "has_income_certificate": p["has_income_certificate"],
            "children_count": len(p.get("children", [])),
            "adult_children_support": any(c.get("can_support") for c in p.get("children", [])),
            "bank_account_aadhaar_linked": True,
        }
    return answers


def flags(result: dict) -> set[str]:
    return {i["reason"] for i in result["issues"] if i["code"] not in COLLECTION_CODES}


@pytest.mark.parametrize("persona", PERSONAS["personas"], ids=lambda p: p["id"])
def test_persona_expected_flags(persona, specs):
    result = precheck(specs[persona["target_service"]], answers_for(persona), documents_for(persona["id"]),
                      today=TODAY)
    assert flags(result) == set(persona["expected_flags"])
    if not persona["expected_flags"]:
        assert result["ok"] and not result["issues"], result["issues"]


def test_p1_happy_path_is_ready(specs):
    p = PERSONAS["personas"][0]
    result = precheck(specs["income_certificate"], answers_for(p), documents_for(p["id"]), today=TODAY)
    assert result["ok"] and result["errors"] == 0 and result["warnings"] == 0
    assert result["eligibility"]["eligible"] is True


def test_p2_name_mismatch_has_hindi_fix_with_both_names(specs):
    p = next(x for x in PERSONAS["personas"] if x["id"] == "p2_name_mismatch")
    result = precheck(specs["income_certificate"], answers_for(p), documents_for(p["id"]), today=TODAY)
    issue = next(i for i in result["issues"] if i["code"] == "name_mismatch")
    assert issue["details"]["initials_only"] is True
    assert issue["fix_hi"] and "शपथ पत्र" in issue["fix_hi"]
    assert issue["details"]["left_value"] in issue["fix_hi"] and issue["details"]["right_value"] in issue["fix_hi"]


def test_p2_phone_photo_variant_flags_the_same(specs):
    p = next(x for x in PERSONAS["personas"] if x["id"] == "p2_name_mismatch")
    result = precheck(specs["income_certificate"], answers_for(p), documents_for(p["id"], "phone_photo"),
                      today=TODAY)
    assert flags(result) == set(p["expected_flags"])


def test_p3_issues_are_in_priority_order(specs):
    p = next(x for x in PERSONAS["personas"] if x["id"] == "p3_address_outdated")
    result = precheck(specs["income_certificate"], answers_for(p), documents_for(p["id"]), today=TODAY)
    severities = [i["severity"] for i in result["issues"] if i["code"] not in COLLECTION_CODES]
    assert severities == sorted(severities, key=lambda s: s != "error")


def test_hindi_spoken_name_matches_latin_id_card(specs):
    """Answers typed/spoken in Devanagari must match Latin document fields (transliteration)."""
    p = next(x for x in PERSONAS["personas"] if x["id"] == "p1_happy")
    answers = answers_for(p) | {"applicant_name": p["name_hi"]}
    result = precheck(specs["income_certificate"], answers, documents_for(p["id"]), today=TODAY)
    assert not any(i["code"] == "name_mismatch" for i in result["issues"]), result["issues"]
