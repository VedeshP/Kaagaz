"""Vision layer without network: a fake provider replays ground truth through the real pipeline."""

from __future__ import annotations

import json

import pytest

from vision import extract as ex
from vision import store
from vision.compare import compare_dates, compare_documents, compare_names
from vision.doctypes import DOC_TYPES, json_schema, resolve_doc_type

from .conftest import DOC_INDEX, ROOT


def fake_provider(truth: dict, confidence: float = 0.95, calls: list | None = None):
    """Answers like a vision model would, from ground-truth fields."""
    def call(data, mime, doc):
        if calls is not None:
            calls.append(doc.id)
        fields = {}
        for name in doc.fields:
            v = truth.get(f"{name}_as_printed", truth.get(name, ""))
            fields[name] = {"value": "" if v is None else str(v), "confidence": confidence if v else 0}
        raw = {"doc_type_detected": doc.id, "is_specimen": True, "legibility": "good", "fields": fields}
        if doc.members:
            raw["members"] = [m | {"confidence": confidence} for m in truth.get("members", [])]
        return raw, "fake:model"
    return call


def failing_provider(data, mime, doc):
    raise RuntimeError("quota exhausted")


@pytest.fixture()
def tmp_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(ex, "RUNTIME_CACHE", tmp_path / "runtime")
    monkeypatch.setattr(ex, "DEMO_CACHE", tmp_path / "demo")
    return tmp_path


def demo(persona: str, kind: str, variant: str = "clean") -> tuple[str, dict]:
    im = next(i for i in DOC_INDEX["images"]
              if i["persona_id"] == persona and i["doc_kind"] == kind and i["variant"] == variant)
    data = (ROOT / "data" / "documents" / im["path"]).read_bytes()
    return store.image_id_for(data), im


def test_every_demo_image_is_resolvable():
    for im in DOC_INDEX["images"]:
        data = (ROOT / "data" / "documents" / im["path"]).read_bytes()
        assert store.find(store.image_id_for(data)) is not None
        assert resolve_doc_type(im["spec_doc_id"]) is not None


def test_store_rejects_path_tricks_and_non_images(tmp_path, monkeypatch):
    assert store.find("../../etc/passwd") is None and store.find("ABC") is None
    monkeypatch.setattr(store, "UPLOADS", tmp_path)
    with pytest.raises(ValueError):
        store.save_upload(b"not an image")
    png = (ROOT / "data" / "documents" / "p1_happy" / "id_card.png").read_bytes()
    saved = store.save_upload(png)
    assert saved["mime"] == "image/png" and store.find(saved["image_id"]) is not None


def test_schemas_are_valid_objects():
    for doc in DOC_TYPES.values():
        schema = json_schema(doc)
        assert set(schema["properties"]["fields"]["required"]) == set(doc.fields)
        assert ("members" in schema["properties"]) == doc.members
    strict = ex._strict(json_schema(DOC_TYPES["ration_card"]))
    assert strict["additionalProperties"] is False
    assert strict["properties"]["members"]["items"]["additionalProperties"] is False


def test_ration_card_roundtrip_keeps_initials_and_members(tmp_cache):
    image_id, im = demo("p2_name_mismatch", "ration_card")
    res = ex.extract_document(image_id, "ration_card", providers=[fake_provider(im["fields"])])
    f = res["fields"]
    assert f["head_name"] == "Ramesh K. Verma" and f["head_name_hi"] == "रमेश के. वर्मा"
    assert [m["name"] for m in f["members"]] == ["Ramesh K. Verma", "Geeta Verma", "Ankit Verma"]
    assert res["doc_type_matches"] and res["is_specimen"] and not res["cached"]
    assert list((tmp_cache / "demo").glob("*.json")), "demo images must be cached in the committed dir"


def test_dates_normalised_and_printed_form_kept(tmp_cache):
    image_id, im = demo("p2_name_mismatch", "id_card")
    res = ex.extract_document(image_id, "aadhaar", providers=[fake_provider(im["fields"])])
    assert res["fields"]["dob"] == "1979-09-05" and res["fields"]["dob_as_printed"] == "05/09/1979"
    assert res["fields"]["id_number"] == "XXXX XXXX 0002"


def test_cache_hit_makes_no_call(tmp_cache):
    image_id, im = demo("p1_happy", "self_declaration")
    calls: list = []
    ex.extract_document(image_id, "self_declaration", providers=[fake_provider(im["fields"], calls=calls)])
    again = ex.extract_document(image_id, "self_declaration", providers=[fake_provider(im["fields"], calls=calls)])
    assert again["cached"] and calls == ["self_declaration"]
    assert again["fields"]["annual_income"] == 72000 and again["fields"]["type"] == "self_declaration"


def test_fallback_chain_and_total_failure(tmp_cache):
    image_id, im = demo("p3_address_outdated", "salary_slip")
    res = ex.extract_document(image_id, "salary_slip", providers=[failing_provider, fake_provider(im["fields"])])
    assert res["model"] == "fake:model" and "quota" in res["fallback_errors"][0]
    image_id, _ = demo("p3_address_outdated", "id_card")
    res = ex.extract_document(image_id, "aadhaar", providers=[failing_provider])
    assert res["error"] == "vision_unavailable" and res["message_hi"]


def test_full_aadhaar_number_is_masked_and_low_confidence_flagged(tmp_cache):
    image_id, im = demo("p1_happy", "id_card")
    truth = im["fields"] | {"id_number": "1234 5678 9012", "address": "Plot 1, 4321 8765 2109 Lane - 261303"}
    res = ex.extract_document(image_id, "aadhaar", providers=[fake_provider(truth, confidence=0.45)])
    assert res["fields"]["id_number"] == "XXXX XXXX 9012"
    assert "4321 8765 2109" not in json.dumps(res) and "XXXX XXXX 2109" in res["fields"]["address"]
    assert "name" in res["low_confidence"]


def test_salary_annual_income_derived_from_monthly(tmp_cache):
    image_id, im = demo("p2_name_mismatch", "salary_slip")
    truth = {k: v for k, v in im["fields"].items() if k != "annual_income"}
    res = ex.extract_document(image_id, "salary_slip", providers=[fake_provider(truth)])
    assert res["fields"]["annual_income"] == 11500 * 12 and any("derived" in n for n in res["notes"])


def test_wrong_document_type_detected(tmp_cache):
    image_id, im = demo("p1_happy", "ration_card")

    def says_id_card(data, mime, doc):
        raw, model = fake_provider(im["fields"])(data, mime, doc)
        return raw | {"doc_type_detected": "aadhaar"}, model
    res = ex.extract_document(image_id, "ration_card", providers=[says_id_card])
    assert res["doc_type_matches"] is False


def test_unknown_image():
    assert ex.extract_document("0123456789abcdef", "aadhaar", providers=[])["error"] == "unknown_image"


# ---------- compare ----------

@pytest.mark.parametrize("a,b,verdict", [
    (["Ramesh Kumar Verma"], ["Ramesh K. Verma"], "minor_variant"),
    (["Ramesh Kumar Verma"], ["रमेश के. वर्मा"], "minor_variant"),
    (["Sunita Devi"], ["सुनीता देवी"], "match"),
    (["Shri Ramesh Kumar Verma"], ["RAMESH KUMAR VERMA"], "match"),
    (["Ramesh Kumar Verma"], ["Suresh Kumar Verma"], "mismatch"),
    (["Ramesh Kumar Verma"], ["Ramesh Kumar Sharma"], "mismatch"),
])
def test_compare_names(a, b, verdict):
    assert compare_names(a, b)["verdict"] == verdict


def test_compare_dates():
    assert compare_dates("15/08/1985", "1985-08-15")["verdict"] == "match"
    assert compare_dates("15/08/1985", "1985")["reason"] == "year_only"
    assert compare_dates("15/08/1985", "16/08/1985")["verdict"] == "mismatch"


@pytest.mark.parametrize("persona,consistent,expected", [
    ("p1_happy", True, set()),
    ("p2_name_mismatch", True, {("name", "initials")}),
    ("p3_address_outdated", False, {("address", "pin")}),
    ("p4_widow_no_income_cert", True, set()),
])
def test_compare_documents_personas(persona, consistent, expected):
    docs = {i["spec_doc_id"]: i["fields"] for i in DOC_INDEX["images"]
            if i["persona_id"] == persona and i["variant"] == "clean"}
    r = compare_documents(docs)
    assert r["consistent"] is consistent
    assert {(p["kind"], p["reason"]) for p in r["pairs"] if p["verdict"] != "match"} == expected
    assert r["applicant_on_ration_card"] is True


def test_compare_with_declared_answers():
    r = compare_documents({"aadhaar": {"name": "Anil Kumar Yadav", "dob": "1984-03-12"}},
                          {"applicant_name": "Sunil Singh", "dob": "12/03/1984"})
    verdicts = {p["kind"]: p["verdict"] for p in r["pairs"]}
    assert verdicts == {"name": "mismatch", "dob": "match"} and not r["consistent"]


def test_phone_photos_are_downscaled_and_rotated():
    from io import BytesIO

    from PIL import Image

    big = Image.new("RGB", (4000, 3000), "white")
    exif = big.getexif()
    exif[0x0112] = 6  # "rotate 90" flag, as phones write it
    buf = BytesIO()
    big.save(buf, "JPEG", exif=exif)
    data, mime = ex.prepare_image(buf.getvalue(), "image/jpeg")
    out = Image.open(BytesIO(data))
    assert mime == "image/jpeg" and max(out.size) == 1600 and out.size[1] > out.size[0]  # upright portrait
    small = (ROOT / "data" / "documents" / "p1_happy" / "id_card.png").read_bytes()
    assert ex.prepare_image(small, "image/png") == (small, "image/png")
