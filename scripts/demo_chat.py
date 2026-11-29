"""Play a persona's side of a conversation against the running agent (typing, no voice).

Rehearses the demo end to end with the real LLM: govapi (:8010), MCP (:8011) and the agent
(:8012) must be running. The citizen's lines are fixed; the agent's replies are whatever the
model says, so read them.

Usage:  python scripts/demo_chat.py p2_name_mismatch [--agent http://127.0.0.1:8012]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent

# Citizen lines per persona (Hindi / Hinglish, as spoken). {docs} turns are uploads.
SCRIPTS = {
    "p1_happy": [
        "मुझे आय प्रमाण पत्र बनवाना है, बेटी की स्कॉलरशिप के लिए।",
        "मेरा नाम अनिल कुमार यादव है। पिता का नाम रामसेवक यादव। मैं पुरुष हूँ, जन्म 12 मार्च 1984।",
        "सीतापुर जिला, सिधौली तहसील, गाँव चंदनपुर टोला, मकान नंबर 42, पिन 261303। गाँव में रहते हैं।",
        "खेती और मज़दूरी करते हैं, साल की कुल कमाई 72000 रुपये। मोबाइल 9000000001।",
        {"docs": [("id_card.png", "aadhaar"), ("ration_card.png", "ration_card"),
                  ("self_declaration.png", "self_declaration")]},
        "हाँ, सब सही है। आवेदन जमा कर दीजिए।",
        "मेरा आवेदन कहाँ तक पहुँचा?",
    ],
    "p2_name_mismatch": [
        "Mujhe income certificate chahiye, bete ki scholarship ke liye.",
        "मेरा नाम रमेश कुमार वर्मा है, पिता शिवप्रसाद वर्मा। पुरुष, जन्म 5 सितंबर 1979।",
        "लखनऊ जिला, मोहनलालगंज तहसील, गाँव हरिहरपुर पट्टी, मकान 7/118, पिन 226301। गाँव है।",
        "मैं सिक्योरिटी गार्ड की नौकरी करता हूँ, साल की कमाई 138000 रुपये। मोबाइल 9000000002।",
        {"docs": [("id_card.png", "aadhaar"), ("ration_card_phone_photo.png", "ration_card"),
                  ("salary_slip.png", "salary_slip")]},
        "अच्छा, तो अभी क्या करूँ?",
    ],
}


def summarize_events(events: list[dict]) -> str:
    out = []
    for e in events:
        t = e["type"]
        if t == "issues":
            out.append("issues: " + ", ".join(f"{i['severity']}:{i['reason']}" for i in e["issues"]) if e["issues"]
                       else "issues: none (ok)")
        elif t == "application":
            out.append(f"application {e['application']['id']} pdf={e['pdf_url']}")
        elif t == "document":
            out.append(f"read {e['doc_id']}")
        elif t == "location":
            loc = e["location"]
            out.append("location: " + " / ".join((loc.get(k) or {}).get("name_en", "-") for k in
                                                 ("district", "subdistrict", "village")))
        else:
            out.append(t)
    return "; ".join(out)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("persona", choices=sorted(SCRIPTS))
    parser.add_argument("--agent", default="http://127.0.0.1:8012")
    args = parser.parse_args()
    http = httpx.Client(base_url=args.agent, timeout=120)
    sid = http.post("/session", json={"lang": "hi"}).json()["session_id"]
    print(f"session {sid}\n")
    for line in SCRIPTS[args.persona]:
        uploads = []
        if isinstance(line, dict):
            for filename, doc_type in line["docs"]:
                data = (ROOT / "data" / "documents" / args.persona / filename).read_bytes()
                r = http.post("/upload", files={"file": (filename, data, "image/png")},
                              data={"session_id": sid, "doc_type": doc_type}).json()
                uploads.append({"image_id": r["image_id"], "doc_type": doc_type})
            text = ""
            print(f"CITIZEN  [sends photos: {', '.join(d for _, d in line['docs'])}]")
        else:
            text = line
            print(f"CITIZEN  {text}")
        t = time.time()
        r = http.post("/chat", json={"session_id": sid, "text": text, "uploads": uploads})
        if r.status_code != 200:
            print(f"ERROR {r.status_code}: {r.text[:500]}")
            sys.exit(1)
        res = r.json()
        tools = ", ".join(c["name"] + ("" if c["ok"] else "(!)") for c in res["tool_calls"])
        print(f"KAAGAZ   {res['reply']}")
        print(f"         [{time.time() - t:.1f}s {res['model']}] tools: {tools or '-'}")
        if res["events"]:
            print(f"         events: {summarize_events(res['events'])}")
        print()
    state = http.get(f"/session/{sid}").json()
    print(json.dumps({k: state[k] for k in ("service_id", "stage", "answers")}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
