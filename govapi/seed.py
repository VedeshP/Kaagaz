"""Seed fictional certificates and the initial service specs. Idempotent.

All people below are fictional. By default income_certificate is published and
widow_pension is loaded as a draft, so the demo can publish it live from the console.
"""

from __future__ import annotations

import os
from pathlib import Path

from common.spec import load_spec_file

from . import db
from .registry import save_spec

ROOT = Path(__file__).resolve().parent.parent

CERTIFICATES = [
    ("incer", "UPINC2026000101", "INCER5512340987", "Meera Kushwaha", "2026-03-14", {
        "name": "Meera Kushwaha", "father_or_husband_name": "Late Harish Kushwaha",
        "address": "Village Bhitari, Tehsil Saidpur, District Ghazipur, Uttar Pradesh - 233304",
        "annual_income": 54000, "valid_till": "2029-03-13", "issuing_authority": "Tehsildar Saidpur"}),
    ("incer", "UPINC2026000102", "INCER5512340988", "Anil Kumar Yadav", "2025-12-02", {
        "name": "Anil Kumar Yadav", "father_or_husband_name": "Ramsewak Yadav",
        "address": "House No. 42, Village Chandanpur Tola, Tehsil Sidhauli, District Sitapur, Uttar Pradesh - 261303",
        "annual_income": 72000, "valid_till": "2028-12-01", "issuing_authority": "Tehsildar Sidhauli"}),
    # Husband of persona p4 (Shanti Devi, who has NO income certificate yet).
    ("dtcer", "UPDTH2025004417", "DTCER7700112233", "Ramnaresh", "2025-08-28", {
        "deceased_name": "Ramnaresh", "date_of_death": "2025-08-14", "age_at_death": 56,
        "place_of_death": "Village Saraiya Malik, Tehsil Nawabganj, District Barabanki",
        "spouse_name": "Shanti Devi", "registration_number": "D-2025-BBK-004417",
        "informant": "Shanti Devi"}),
    ("btcer", "UPBRT2024009001", "BTCER3300445566", "Asha Verma", "2024-02-11", {
        "name": "Asha Verma", "date_of_birth": "2024-01-28", "gender": "F",
        "place_of_birth": "CHC Mohanlalganj, Lucknow", "mother_name": "Kavita Verma",
        "father_name": "Anil Verma"}),
    ("ctcer", "UPCST2025001234", "CTCER9900887766", "Mohan Lal", "2025-08-05", {
        "name": "Mohan Lal", "father_name": "Ram Lal", "category": "OBC",
        "subCategory": "Kurmi", "address": "Village Rampur, District Barabanki, UP"}),
    ("dmcer", "UPDOM2025007788", "DMCER4455667788", "Priya Singh", "2025-07-19", {
        "name": "Priya Singh", "father_name": "Vijay Singh",
        "address": "Civil Lines, District Prayagraj, UP 211001", "resident_since": "2004"}),
    ("dpicr", "UPDPC2025000555", "DPICR1122334455", "Gopal Mishra", "2025-09-09", {
        "name": "Gopal Mishra", "disability_type": "Locomotor", "disability_percent": 60,
        "udid": "UP0920250000555", "address": "Sigra, District Varanasi, UP"}),
]


def _files(var: str, default: str) -> list[str]:
    # Unset or empty (as copied from .env.example) means the default. Use "none" to seed nothing.
    raw = (os.getenv(var) or "").strip() or default
    return [] if raw.casefold() == "none" else [s.strip() for s in raw.split(",") if s.strip()]


def seed() -> None:
    db.init()
    with db.connect() as c:
        c.executemany(
            "INSERT OR IGNORE INTO certificates VALUES (?,?,?,?,?,?)",
            [(d, a, cid, name, db.dumps(data), issued) for d, a, cid, name, issued, data in CERTIFICATES],
        )
        existing = {r["id"] for r in c.execute("SELECT id FROM services")}

    # Spec files (relative to the repo root) loaded only on first start.
    for files, publish in ((_files("GOVAPI_SEED_SPECS", "specs/income_certificate.yaml"), True),
                           (_files("GOVAPI_SEED_DRAFTS", "specs/widow_pension.yaml"), False)):
        for f in files:
            path = ROOT / f
            spec = load_spec_file(path)
            if spec.id not in existing:
                save_spec(spec, source_yaml=path.read_text(encoding="utf-8"), publish=publish)
                existing.add(spec.id)


def reset() -> None:
    """Delete the database and seed again (demo reset)."""
    path = db.db_path()
    if path.exists():
        path.unlink()
    seed()


if __name__ == "__main__":
    reset()
    print(f"Seeded {db.db_path()}")
