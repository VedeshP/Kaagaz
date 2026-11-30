"""Play the sample runs on a running Kaagaz, local or deployed, so it has demo data to show.

1. Four fictional citizens apply for an income certificate (one is correctly stopped).
2. The officer approves one, rejects one with a reason, and puts one under review.
3. A rule file is published, its five tools are checked, and it is withdrawn again for the live demo.

Local:     docker compose --profile tools run --rm -T tools python scripts/sample_runs.py
Deployed:  docker compose --profile tools run --rm -T tools python scripts/sample_runs.py --url https://...
On a locked deployment it signs in as the demo user, so no key is needed. Uses about 12,000 Groq tokens.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
PAUSE = 4  # seconds between turns: stays inside the free per-minute limits

RUNS = {
 "Anil (all correct)": ("p1_happy", [("id_card","aadhaar"),("ration_card","ration_card"),("self_declaration","self_declaration")], [
  "मुझे आय प्रमाण पत्र बनवाना है, बेटी की छात्रवृत्ति के लिए।", "मेरा नाम अनिल कुमार यादव है, पिता रामसेवक यादव। पुरुष, जन्म 12 मार्च 1984।",
  "सीतापुर ज़िला, सिधौली तहसील, गाँव चंदनपुर टोला, मकान 42, पिन 261303। गाँव में रहते हैं।", "खेती करते हैं, साल की कमाई 72000 रुपये। मोबाइल 9000000001।"]),
 "Ramesh (name mismatch)": ("p2_name_mismatch", [("id_card","aadhaar"),("ration_card","ration_card"),("salary_slip","salary_slip")], [
  "मुझे आय प्रमाण पत्र बनवाना है, बेटे की छात्रवृत्ति के लिए।", "मेरा नाम रमेश कुमार वर्मा है, पिता शिवप्रसाद वर्मा। पुरुष, जन्म 5 सितंबर 1979।",
  "लखनऊ ज़िला, मोहनलालगंज तहसील, गाँव हरिहरपुर पट्टी, मकान 7/118, पिन 226301। गाँव में रहते हैं।", "नौकरी करता हूँ, साल की कमाई 138000 रुपये। मोबाइल 9000000002।"]),
 "Shanti (income certificate)": ("p4_widow_no_income_cert", [("id_card","aadhaar"),("ration_card","ration_card"),("self_declaration","self_declaration")], [
  "मुझे आय प्रमाण पत्र बनवाना है, पेंशन के लिए।", "मेरा नाम शांति देवी है, पति स्वर्गीय रामनरेश। महिला, जन्म 2 जून 1974।",
  "बाराबंकी ज़िला, नवाबगंज तहसील, गाँव सरैया मलिक, मकान 15, पिन 225001। गाँव में रहती हूँ।", "कमाई का ज़रिया कुछ और है, साल की कमाई 48000 रुपये। मोबाइल 9000000004।"]),
 "Pradeep (old papers)": ("p3_address_outdated", [("id_card","aadhaar"),("ration_card","ration_card"),("salary_slip","salary_slip")], [
  "मुझे आय प्रमाण पत्र बनवाना है, छात्रवृत्ति के लिए।", "मेरा नाम प्रदीप सिंह चौहान है, पिता महेंद्र सिंह चौहान। पुरुष, जन्म 23 जनवरी 1990।",
  "वाराणसी ज़िला, सदर तहसील, मोहल्ला नई बस्ती वार्ड 14, मकान B-21/9, पिन 221002। शहर में रहते हैं।", "नौकरी करता हूँ, साल की कमाई 156000 रुपये। मोबाइल 9000000003।"]),
}

DECISIONS = {
    "Anil": ("approved", None),
    "Ramesh": ("rejected", "राशन कार्ड पर नाम अलग है; शपथ पत्र लगाकर दोबारा आवेदन कीजिए।"),
    "Shanti": ("under_review", None),
}
STATUS_WORD = {"approved": "स्वीकृत", "rejected": "शपथ पत्र", "under_review": "जाँच"}


def citizen(c: httpx.Client, folder: str, docs: list, lines: list[str]) -> tuple[str, str | None]:
    sid = c.post("/session", json={"lang": "hi"}).raise_for_status().json()["session_id"]

    def chat(text: str = "", ups: list | None = None) -> dict:
        time.sleep(PAUSE)
        return c.post("/chat", json={"session_id": sid, "text": text, "uploads": ups or []}).raise_for_status().json()

    for line in lines:
        r = chat(line)
    for _ in range(3):  # an answer lost to a rate limit is asked again
        if r["session"]["stage"] == "collecting_documents":
            break
        time.sleep(8)
        r = chat("छात्रवृत्ति के लिए।" if "किस काम" in r["reply"] else " ".join(lines[1:]))
    ups = []
    for name, doc_type in docs:
        image = c.get(f"/specimens/{folder}/{name}.png").raise_for_status().content
        up = c.post("/upload", files={"file": (f"{name}.png", image, "image/png")},
                    data={"session_id": sid, "doc_type": doc_type}).raise_for_status().json()
        ups.append({"image_id": up["image_id"], "doc_type": doc_type})
    r = chat("", ups)
    found = [i["reason"] for e in r["events"] if e["type"] == "issues" for i in e["issues"]]
    r = chat("ठीक है, आवेदन जमा कर दीजिए।")
    print("   problems found:", ", ".join(found) or "none")
    return sid, (r["session"]["application"] or {}).get("id")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", help="deployed site, e.g. https://kaagaz-xxxx.run.app (default: the Compose services)")
    args = ap.parse_args()
    site = (args.url or "http://agent:8012").rstrip("/")
    gov_url = f"{site}/gov" if args.url else "http://govapi:8010"
    c = httpx.Client(base_url=site, timeout=120)
    gov = httpx.Client(base_url=gov_url, timeout=60)
    session = gov.get("/studio/session").raise_for_status().json()
    if not session["ok"] and gov.post("/studio/demo").status_code != 200:
        print("The Studio is locked and demo sign-in is off: nothing was run.")
        return 1
    print("Signed in as", gov.get("/studio/session").json()["role"])

    failed, apps = [], {}

    def check(ok: bool, what: str) -> None:
        print(("   ok    " if ok else "   FAIL  ") + what)
        if not ok:
            failed.append(what)

    for who, (folder, docs, lines) in RUNS.items():
        print(who)
        sid, app_id = citizen(c, folder, docs, lines)
        name = who.split()[0]
        if name in DECISIONS:
            check(bool(app_id), f"submitted as {app_id}")
            apps[name] = (sid, app_id)
        else:
            check(app_id is None, "correctly stopped before submission")

    print("Officer")
    for name, (status, reason) in DECISIONS.items():
        sid, app_id = apps.get(name, (None, None))
        if not app_id:
            continue
        body = {"status": status, "reason": reason, "officer": "Tehsildar (demo)"}
        r = gov.patch(f"/applications/{app_id}", json=body)
        check(r.status_code == 200, f"{app_id} {status}")
        said = c.post("/chat", json={"session_id": sid, "text": "मेरा आवेदन कहाँ तक पहुँचा?"}).json()["reply"]
        check(STATUS_WORD[status] in said, f"citizen hears: {said[:70]}")

    print("Dynamic MCP")
    spec = ROOT / "specs" / "samples" / "old_age_pension.yaml"
    path = spec if spec.exists() else None
    samples = {s["file"]: s["text"] for s in gov.get("/studio/samples").json()}
    text = path.read_text(encoding="utf-8") if path else samples["old_age_pension.yaml"]
    if any(s["id"] == "old_age_pension" for s in gov.get("/services").json()):
        print("   old_age_pension is already live (someone is using it): left alone")
    else:
        started = time.time()
        gov.post("/services/specs?publish=true", content=text.encode()).raise_for_status()
        mine: list = []
        while len(mine) < 5 and time.time() - started < 15:
            mine = [t for t in gov.get("/studio/live/state").json()["tools"] if t["service_id"] == "old_age_pension"]
            time.sleep(0.1)
        check(len(mine) == 5, f"5 tools live {time.time() - started:.1f} s after the upload")
        r = gov.post("/studio/live/call", json={"name": "old_age_pension__eligibility",
                                                "arguments": {"answers": {"age": 45, "annual_income": 30000}}}).json()
        check(r["ok"] and r["result"]["eligible"] is False, "the new tool refuses a 45-year-old")
        bad = gov.post("/services/specs?publish=true", content=samples["zz_broken_example.yaml"].encode())
        check(bad.status_code == 422, "the broken file is refused")
        gov.post("/services/old_age_pension/unpublish")
        time.sleep(2)
        left = [t for t in gov.get("/studio/live/state").json()["tools"] if t["service_id"] == "old_age_pension"]
        check(not left, "removed again: ready for the live demo")

    counts = gov.get("/analytics/rejections").json()["applications_by_status"]
    print(f"Applications now: {counts}")
    print("ALL PASSED" if not failed else f"{len(failed)} FAILED: " + "; ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
