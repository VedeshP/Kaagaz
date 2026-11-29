"""LGD location resolution and PIN validation (offline; no network needed)."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from common.location import gazetteer, place_score, resolve_location
from common.pincode import validate_pincode

ROOT = Path(__file__).resolve().parent.parent


def names(r: dict) -> tuple:
    return tuple((r[k] or {}).get("name_en") for k in ("district", "subdistrict", "village"))


def test_slice_is_complete():
    g = gazetteer()
    assert len(g.districts) == 75 and len(g.subdistricts) == 350
    assert len(g.villages) > 100_000
    assert g.meta["source"].startswith("LGD")


def test_alias_table_codes_exist_and_cover_every_district():
    g = gazetteer()
    rows = list(csv.DictReader((ROOT / "data" / "lgd" / "aliases_hi.csv").open(encoding="utf-8")))
    for row in rows:
        table = g.districts if row["level"] == "district" else g.subdistricts
        assert row["lgd_code"] in table, row
        assert table[row["lgd_code"]].name == row["name_en"], row
    assert {r["lgd_code"] for r in rows if r["level"] == "district"} == set(g.districts)


def test_done_criterion_mohanlalganj_resolves_to_tehsil():
    r = resolve_location("मोहनलालगंज")
    assert names(r)[:2] == ("Lucknow", "Mohanlalganj")
    assert r["subdistrict"]["code"] == "822" and r["subdistrict"]["name_hi"] == "मोहनलालगंज"


@pytest.mark.parametrize("text,expected", [
    ("हरख, बाराबंकी", ("Bara Banki", "Nawabganj", "Harakh")),
    ("गाँव बक्कस", ("Lucknow", "Mohanlalganj", "Bakkas")),
    ("माढ़रमऊ कला", ("Lucknow", "Mohanlalganj", "Madhar Mau Kala")),
    ("main nawabganj tehsil barabanki mein rehti hun", ("Bara Banki", "Nawabganj", None)),
    ("Saidpur Ghazipur", ("Ghazipur", "Saidpur", None)),
    ("इलाहाबाद", ("Prayagraj", None, None)),
    ("noida", ("Gautam Buddha Nagar", None, None)),
    ("bkt lucknow", ("Lucknow", "Bakshi Ka Talab", None)),
])
def test_spoken_places(text, expected):
    assert names(resolve_location(text)) == expected


def test_fictional_village_is_offered_not_auto_picked():
    """Persona villages are fictional: never silently replace them with a real look-alike."""
    r = resolve_location("सरैया मलिक", tehsil="नवाबगंज", district="बाराबंकी")
    assert names(r) == ("Bara Banki", "Nawabganj", None)
    assert r["needs_choice"] and r["village_candidates"]


def test_pin_in_text_is_checked_against_tehsil():
    r = resolve_location("Village Chandanpur Tola, Tehsil Sidhauli, District Sitapur 261303")
    assert names(r)[:2] == ("Sitapur", "Sidhauli")
    assert r["pincode"] == {"pincode": "261303", "known_in_lgd": True, "matches_tehsil": True}


def test_place_score_cross_script():
    assert place_score("मोहनलालगंज", "Mohanlalganj") >= 90
    assert place_score("बाराबंकी", "Bara Banki") == 100
    assert place_score("लखनऊ", "Sitapur") < 50


@pytest.mark.parametrize("pin,district,valid,matches", [
    ("226301", "लखनऊ", True, True),
    ("226301", "बाराबंकी", True, False),
    ("225001", "Barabanki", True, True),
    ("012345", None, False, None),
])
def test_validate_pincode_offline(pin, district, valid, matches):
    r = validate_pincode(pin, district, offline=True)
    assert r["valid"] is valid
    assert r.get("matches_district") is matches
    if matches is False:
        assert "बाराबंकी" in r["message_hi"]


def test_validate_pincode_outside_up_offline_is_unknown():
    r = validate_pincode("110001", "Delhi", offline=True)
    assert r["valid"] is None and r["district_checked"]["lgd_district"] is None
