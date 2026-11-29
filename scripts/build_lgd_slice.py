"""Build the Uttar Pradesh slice of the Local Government Directory (LGD).

Source: the daily LGD mirror by ramSeraph (https://github.com/ramSeraph/opendata), which republishes
the official lgdirectory.gov.in data as parquet. File URLs are content-hashed, so they are read from
the index every time.

Output: data/lgd/up_lgd.json.gz (committed), a compact slice that common/location.py loads into
memory. It works offline, which the live finale demo needs.

Usage:  python scripts/build_lgd_slice.py [--cache DIR]
Needs:  pyarrow (pip install -r requirements-dev.txt)
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import tempfile
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.compute as pc
import pyarrow.parquet as pq

INDEX_URL = "https://ramseraph.github.io/opendata/lgd/data/metadata.json"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "lgd" / "up_lgd.json.gz"
UP_STATE_CODE = "9"  # confirmed in the `states` dataset (2026-11-29)
DATASETS = ("states", "districts", "subdistricts", "villages", "pincode_villages",
            "urban_local_bodies", "pincode_urban")


def fetch(url: str, dest: Path, sha256: str | None = None) -> Path:
    if dest.exists() and (not sha256 or hashlib.sha256(dest.read_bytes()).hexdigest() == sha256):
        return dest
    print(f"  downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "kaagaz-lgd-builder"})
    with urllib.request.urlopen(req, timeout=120) as r:
        data = r.read()
    if sha256 and hashlib.sha256(data).hexdigest() != sha256:
        raise RuntimeError(f"checksum mismatch for {url}")
    dest.write_bytes(data)
    return dest


def up_rows(path: Path) -> list[dict]:
    table = pq.read_table(path)
    return table.filter(pc.equal(table["state_code"], UP_STATE_CODE)).to_pylist()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", type=Path, default=Path(tempfile.gettempdir()) / "kaagaz_lgd")
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)

    print(f"reading index {INDEX_URL}")
    index_path = args.cache / "metadata.json"
    urllib.request.urlretrieve(INDEX_URL, index_path)
    index = json.loads(index_path.read_text(encoding="utf-8"))["datasets"]

    files, observed = {}, {}
    for name in DATASETS:
        daily = index[name]["daily"]
        files[name] = fetch(daily["file"]["url"], args.cache / f"{name}.parquet", daily["file"]["sha256"])
        observed[name] = daily.get("observed_on")

    state = next(r for r in up_rows(files["states"]))
    assert state["state_name"] == "Uttar Pradesh", state

    districts = sorted(({"code": r["district_code"], "name": r["district_name"]} for r in up_rows(files["districts"])),
                       key=lambda d: d["name"])
    subdistricts = sorted(({"code": r["subdistrict_code"], "name": r["subdistrict_name"],
                            "district_code": r["district_code"]} for r in up_rows(files["subdistricts"])),
                          key=lambda s: (s["district_code"], s["name"]))

    pins_by_village: dict[str, set[str]] = defaultdict(set)
    for r in up_rows(files["pincode_villages"]):
        if r["pincode"]:
            pins_by_village[r["village_code"]].add(r["pincode"])

    # Villages as compact rows: [code, name, name_local, subdistrict_code, category, pins]
    villages = []
    for r in up_rows(files["villages"]):
        if r.get("village_status") and r["village_status"] != "Inhabitant":
            continue  # skip uninhabited / forest villages
        villages.append([r["village_code"], r["village_name"], r["village_name_local"] or "",
                         r["subdistrict_code"], (r["village_category"] or "")[:1],
                         sorted(pins_by_village.get(r["village_code"], ()))])

    pins_by_ulb: dict[str, set[str]] = defaultdict(set)
    for r in up_rows(files["pincode_urban"]):
        if r["pincode"]:
            pins_by_ulb[r["local_body_code"]].add(r["pincode"])
    urban = [[r["local_body_code"], r["local_body_name"],
              r["local_body_name_local"] if r["local_body_name_local"] != r["local_body_name"] else "",
              sorted(pins_by_ulb.get(r["local_body_code"], ()))]
             for r in up_rows(files["urban_local_bodies"])]

    slice_ = {
        "source": "LGD daily mirror (ramSeraph/opendata), from lgdirectory.gov.in",
        "index": INDEX_URL,
        "observed_on": observed,
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "state": {"code": UP_STATE_CODE, "name": state["state_name"], "name_hi": "उत्तर प्रदेश"},
        "districts": districts,
        "subdistricts": subdistricts,
        "village_columns": ["code", "name", "name_local", "subdistrict_code", "category", "pins"],
        "villages": villages,
        "urban_columns": ["code", "name", "name_local", "pins"],
        "urban_local_bodies": urban,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(OUT, "wt", encoding="utf-8", compresslevel=9) as f:
        json.dump(slice_, f, ensure_ascii=False, separators=(",", ":"))

    with_local = sum(1 for v in villages if v[2])
    with_pin = sum(1 for v in villages if v[5])
    print(f"wrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB): {len(districts)} districts, "
          f"{len(subdistricts)} tehsils, {len(villages)} villages ({with_local} with Hindi name, "
          f"{with_pin} with PIN), {len(urban)} urban local bodies")


if __name__ == "__main__":
    main()
