"""Field-level accuracy of extract_document on the SPECIMEN images vs data/documents/index.json.

Runs extraction on every demo image (cached results are reused; --fresh ignores the cache),
which also fills the committed demo cache data/documents/extractions/ so the demo makes zero
vision calls. Target (Phase 4 done-criterion): >= 90% of fields correct.

Usage:  python scripts/check_extraction_accuracy.py [--fresh] [--persona p2_name_mismatch]
Needs:  GEMINI_API_KEY in .env (only for images not cached yet)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from common.location import place_score  # noqa: E402
from common.text import extract_pin, fold, is_devanagari, norm_address  # noqa: E402
from rules.engine import address_similarity  # noqa: E402
from vision import store  # noqa: E402
from vision.doctypes import resolve_doc_type  # noqa: E402
from vision.extract import extract_document  # noqa: E402

INDEX = ROOT / "data" / "documents" / "index.json"
REPORT = ROOT / "data" / "documents" / "extractions" / "accuracy_report.json"
SKIP = {"type", "dob_as_printed"}


def _norm(v) -> str:
    s = unicodedata.normalize("NFC", str(v)).casefold()
    return "".join(ch for ch in s if ch.isalnum())


def same(field: str, expected, got) -> bool:
    if got is None:
        return False
    if isinstance(expected, dict):  # e.g. income_sources {"agriculture": 54000} vs "Agriculture, Labour"
        return {_norm(k) for k in expected} == {_norm(x) for x in str(got).split(",") if x.strip()}
    if isinstance(got, str) and is_devanagari(got) and not is_devanagari(str(expected)):
        # The document prints only Hindi here; the model rightly copied it as printed.
        if "address" in field:
            return address_similarity(expected, got) >= 85 and extract_pin(expected) == extract_pin(got)
        return place_score(expected, got) >= 85
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        try:
            return float(got) == float(expected)
        except (TypeError, ValueError):
            return False
    if _norm(expected) == _norm(got):
        return True
    if "address" in field:  # tolerate punctuation/spacing differences in long addresses
        return address_similarity(expected, got) >= 97 and norm_address(expected)[-6:] == norm_address(got)[-6:]
    return fold(expected) == fold(got) and fold(expected) != ""


def score_members(expected: list, got: list) -> tuple[int, int, list]:
    ok, misses = 0, []
    got = got or []
    for i, m in enumerate(expected):
        g = got[i] if i < len(got) else {}
        for k in ("name", "name_hi", "age"):
            if k in m:
                if same(k, m[k], g.get(k)):
                    ok += 1
                else:
                    misses.append({"field": f"members[{i}].{k}", "expected": m[k], "got": g.get(k)})
    total = sum(1 for m in expected for k in ("name", "name_hi", "age") if k in m)
    return ok, total, misses


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fresh", action="store_true", help="ignore cached extractions")
    parser.add_argument("--persona")
    args = parser.parse_args()

    index = json.loads(INDEX.read_text(encoding="utf-8"))
    total_ok = total = 0
    rows, errors = [], []
    for im in index["images"]:
        if args.persona and im["persona_id"] != args.persona:
            continue
        path = ROOT / "data" / "documents" / im["path"]
        image_id = store.image_id_for(path.read_bytes())
        doc = resolve_doc_type(im["spec_doc_id"])
        t = time.time()
        res = extract_document(image_id, im["spec_doc_id"], use_cache=not args.fresh)
        if "error" in res:
            errors.append({"image": im["path"], **res})
            print(f"ERROR {im['path']}: {res['error']} {res.get('details')}")
            continue
        fields = res["fields"]
        ok = n = 0
        misses = []
        for f, expected in im["fields"].items():
            if f in SKIP or f.endswith("_as_printed"):
                continue
            if f == "members":
                a, b, m = score_members(expected, fields.get("members"))
                ok, n, misses = ok + a, n + b, misses + m
                continue
            if f not in doc.fields:
                continue
            n += 1
            if same(f, expected, fields.get(f)):
                ok += 1
            else:
                misses.append({"field": f, "expected": expected, "got": fields.get(f),
                               "confidence": res["confidence"].get(f)})
        total_ok, total = total_ok + ok, total + n
        rows.append({"image": im["path"], "variant": im["variant"], "correct": ok, "fields": n,
                     "accuracy": round(100 * ok / n, 1) if n else None, "cached": res.get("cached"),
                     "model": res.get("model"), "is_specimen": res.get("is_specimen"),
                     "low_confidence": res.get("low_confidence"), "misses": misses})
        print(f"{ok:>3}/{n:<3} {100 * ok / max(n, 1):5.1f}%  {im['path']:<55} "
              f"{'cache' if res.get('cached') else f'{time.time() - t:.1f}s'}")
        for m in misses:
            print(f"        x {m['field']}: expected {m['expected']!r} got {m['got']!r}")

    overall = round(100 * total_ok / total, 1) if total else 0.0
    report = {"overall_accuracy_pct": overall, "correct": total_ok, "fields": total, "target_pct": 90,
              "passed": overall >= 90 and not errors, "images": rows, "errors": errors}
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nOVERALL {total_ok}/{total} = {overall}%  (target 90%)  errors: {len(errors)}  -> {REPORT}")
    sys.exit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
