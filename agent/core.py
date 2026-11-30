"""One conversation turn: user text (+ uploaded documents) -> LLM with MCP tools -> reply + UI events.

The LLM talks; the tools decide. Session state lives here, so the model never has to resend
answers or document fields: calls to `<service>__precheck / __eligibility / __submit` are filled
from the session, and `<service>__questions` gets the answered keys automatically.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from pathlib import Path

from rules.engine import COLLECTION_CODES

from . import config, pdf
from .llm import FORCED_TOOL_PROVIDERS, LLM
from .mcp_client import MCP
from .session import Session

log = logging.getLogger("kaagaz.agent")
PROMPT = (Path(__file__).parent / "prompts" / "system_hi.md").read_text(encoding="utf-8")
LANG_NAME = {"hi": "Hindi (हिंदी)", "en": "simple English"}
FILLED_ACTIONS = ("__precheck", "__eligibility", "__submit")

FALLBACK_REPLY = {
    "hi": "माफ़ कीजिए, अभी जवाब देने में थोड़ी दिक्कत आ रही है। कृपया एक बार फिर बोलिए।",
    "en": "Sorry, I am having trouble answering right now. Please say that again.",
}
# Fixed sentences (pre-rendered as audio by scripts/precache_demo.py, so keep them stable).
GREETING = {
    "hi": "नमस्ते! मैं कागज़ हूँ। बोलिए, आपको कौन सा सरकारी काम करवाना है?",
    "en": "Namaste! I am Kaagaz. Tell me, which government service do you need help with?",
}
ALL_OK = {
    "hi": "सब कागज़ सही हैं। क्या मैं आवेदन जमा कर दूँ?",
    "en": "All your papers match. Shall I submit the application?",
}
NOT_HEARD = {
    "hi": "माफ़ कीजिए, आवाज़ साफ़ नहीं आई। कृपया एक बार फिर बोलिए, या नीचे लिख दीजिए।",
    "en": "Sorry, I could not hear that clearly. Please say it again, or type it below.",
}


def status_phrase(status: dict, lang: str = "hi") -> str:
    """Spoken application status, with the officer's reason when it was rejected."""
    app_id, state = status.get("id", ""), status.get("status")
    if lang == "en":
        text = f"Application {app_id}: {state.replace('_', ' ') if state else 'unknown'}."
        return text + (f" The officer wrote: {status['reason']}" if status.get("reason") else "")
    text = f"आपका आवेदन {app_id}: {status.get('status_hi') or state}।"
    if state == "rejected" and status.get("reason"):
        text += f" अधिकारी ने लिखा है: {status['reason']} इसे ठीक करके दोबारा आवेदन कीजिए।"
    elif state == "approved":
        text += " आपका प्रमाण पत्र बन गया है।"
    return text


def checklist_phrase(documents: list[dict], lang: str = "hi") -> str | None:
    """'Now send photos of: ...' for documents not received yet (None if nothing is missing)."""
    hi = lang != "en"
    missing = [d["name_hi" if hi else "name_en"] for d in documents if not d.get("have") and not d.get("optional")]
    if not missing:
        return None
    return ("अब इन कागज़ों की फ़ोटो भेजिए: " if hi else "Now send photos of: ") + ", ".join(missing) + ("।" if hi else ".")

LOCAL_TOOLS = [
    {"name": "set_service",
     "description": "Choose the service the citizen is applying for (an id from list_services). If it needs a "
                    "prerequisite certificate the citizen lacks, the active service switches to the prerequisite "
                    "first (the result says so).",
     "input_schema": {"type": "object", "properties": {
         "service_id": {"type": "string"},
         "already_have_prerequisites": {"type": "boolean",
                                        "description": "true only if the citizen said they already hold the prerequisite certificate"}},
         "required": ["service_id"]}},
    {"name": "save_answers",
     "description": "Save the citizen's answers by question key (numbers as numbers, yes/no as true/false, "
                    "dates as YYYY-MM-DD). Call this every time the citizen gives information.",
     "input_schema": {"type": "object", "properties": {"answers": {"type": "object"}}, "required": ["answers"]}},
    {"name": "correct_document_field",
     "description": "Fix a value read from a document photo after the citizen confirms or corrects it "
                    "(e.g. a low-confidence name).",
     "input_schema": {"type": "object", "properties": {"doc_id": {"type": "string"}, "field": {"type": "string"},
                                                       "value": {"type": "string"}},
                      "required": ["doc_id", "field", "value"]}},
    {"name": "generate_application_pdf",
     "description": "Make the filled application PDF from the session (done automatically after submit).",
     "input_schema": {"type": "object", "properties": {}}},
]


_FILLED_NOTE = "Optional. Leave empty: the server fills this from the session."


def slim(tool: dict) -> dict:
    """Tools whose answers/documents the server fills get a small schema for the model.

    The full generated schemas of precheck/submit/eligibility are ~4K tokens together, which
    would blow small per-minute token limits on free tiers and add nothing the model needs.
    """
    if not tool["name"].endswith(FILLED_ACTIONS):
        return tool
    props = {"answers": {"type": "object", "description": _FILLED_NOTE},
             "documents": {"type": "object", "description": _FILLED_NOTE}}
    if tool["name"].endswith(("__precheck", "__submit")):
        props["prerequisite_refs"] = {"type": "object", "description": _FILLED_NOTE}
    if tool["name"].endswith("__submit"):
        props["applicant_name"] = {"type": "string", "description": _FILLED_NOTE}
    return tool | {"input_schema": {"type": "object", "properties": props}}


HISTORY_RESULT_CHARS = 2500
PAST_MESSAGES = 8  # earlier turns: last 8 things said (4 exchanges)
# Run by the backend itself (uploads are read automatically; precheck covers comparison).
BACKEND_ONLY_TOOLS = {"extract_document", "compare_documents"}
KEY_SYNONYMS = {
    "father_name": "father_or_husband_name", "husband_name": "father_or_husband_name",
    "pincode": "pin", "pin_code": "pin", "rural_urban": "area_type", "area": "area_type",
    "occupation": "income_source", "income": "annual_income", "yearly_income": "annual_income",
    "name": "applicant_name", "full_name": "applicant_name", "date_of_birth": "dob", "mobile_number": "mobile",
    "phone": "mobile", "address": "address_line", "village": "address_line",
}


def speakable(text: str) -> str:
    """Replies are read aloud: strip markdown, list markers and snake_case keys the model leaked."""
    text = re.sub(r"\b[a-z]+(?:_[a-z]+)+\b", "", text)  # leaked keys: annual_income, purpose_code
    text = re.sub(r"\(\s*(?:YYYY|DD|MM)[^)]*\)", "", text)  # format hints like (YYYY-MM-DD)
    if len(re.findall(r"[?？]", text)) >= 2:  # one question at a time: keep only the first one
        text = text[:re.search(r"[?？]", text).end()]
    text = re.sub(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+", "", text)  # list markers
    text = re.sub(r"[*`#]+", "", text)  # markdown emphasis / code / headings
    text = re.sub(r"\(\s*\)|“\s*”|\"\s*\"", "", text)  # brackets/quotes left empty
    text = re.sub(r"[ \t]*\n+[ \t]*", " ", text)
    return re.sub(r"\s{2,}", " ", text).strip()


CHOICE_WORDS = {  # spoken Hindi / Hinglish -> spec option ids
    "खेती": "agriculture", "किसान": "agriculture", "kheti": "agriculture", "farming": "agriculture",
    "नौकरी": "salary", "तनख्वाह": "salary", "naukri": "salary", "job": "salary", "गार्ड": "salary",
    "दुकान": "business", "व्यापार": "business", "धंधा": "business", "business": "business",
    "मज़दूरी": "labour", "मजदूरी": "labour", "मजदूर": "labour", "mazdoori": "labour", "labour": "labour",
    "पेंशन": "pension", "pension": "pension",
    "स्कॉलरशिप": "scholarship", "छात्रवृत्ति": "scholarship", "scholarship": "scholarship",
    "योजना": "scheme", "दाखिला": "admission", "एडमिशन": "admission",
    "गाँव": "rural", "गांव": "rural", "ग्रामीण": "rural", "village": "rural", "शहर": "urban", "कस्बा": "urban",
    "शहरी": "urban", "town": "urban", "city": "urban",
    "पुरुष": "male", "आदमी": "male", "महिला": "female", "औरत": "female", "स्त्री": "female", "ट्रांसजेंडर": "transgender",
}


def normalize_choices(answers: dict, questions: list[dict]) -> dict:
    """Choice answers must be one of the spec's options: map spoken words, keep the first of several."""
    options = {q["key"]: q.get("options") or [] for q in questions if q.get("type") == "choice"}
    out = dict(answers)
    for key, value in answers.items():
        opts = options.get(key)
        if not opts:
            continue
        items = value if isinstance(value, list) else [value]
        chosen = None
        for item in items:
            text = str(item).strip().casefold()
            if text in opts:
                chosen = text
            else:
                chosen = next((opt for word, opt in CHOICE_WORDS.items() if word.casefold() in text and opt in opts),
                              None)
            if chosen:
                break
        out[key] = chosen or ("other" if "other" in opts else items[0])
    return out


def map_answer_keys(answers: dict, keys: list[str]) -> tuple[dict, dict]:
    """Rename keys the model made up to the spec's question keys. Unknown keys are kept as extras."""
    from rapidfuzz import fuzz, process

    out, renamed = {}, {}
    for k, v in answers.items():
        target = k
        if k not in keys:
            if KEY_SYNONYMS.get(k) in keys:
                target = KEY_SYNONYMS[k]
            elif (p := next((x for x in keys if k.startswith(x + "_") or k.endswith("_" + x)), None)):
                target = p  # tehsil_name -> tehsil
            elif (m := process.extractOne(k, keys, scorer=fuzz.ratio, score_cutoff=80)):
                target = m[0]
        if target != k:
            renamed[k] = target
            if target in answers or target in out:  # don't overwrite a value given under the real key
                continue
        out[target] = v
    return out, renamed


def compact(name: str, result: dict) -> dict:
    """What the model keeps of a tool result: enough to talk about it, small enough for free tiers."""
    if name.endswith(("__precheck", "__submit")) and "issues" in result:
        keep = ("code", "reason", "severity", "fix_hi", "fix_en", "message_en")
        issues = [{k: i[k] for k in keep if i.get(k)} | {k: v for k, v in (i.get("details") or {}).items()
                                                          if k in ("left_value", "right_value", "key", "document")}
                  for i in result["issues"]]
        result = {k: v for k, v in result.items() if k not in ("issues", "eligibility")} | {"issues": issues}
    elif name == "list_services":
        result = result | {"services": [{k: s.get(k) for k in ("id", "name_en", "name_hi", "prerequisites",
                                                              "fee_inr", "sla_days")} for s in result.get("services", [])]}
    elif name == "resolve_location":
        def short(u):
            return u and {k: u.get(k) for k in ("name_en", "name_hi", "code")}
        result = {"district": short(result.get("district")), "subdistrict": short(result.get("subdistrict")),
                  "village": short(result.get("village")), "needs_choice": result.get("needs_choice"),
                  "village_candidates": [short(v) for v in result.get("village_candidates", [])[:4]],
                  "note_hi": result.get("note_hi")}
    text = json.dumps(result, ensure_ascii=False)
    if len(text) > HISTORY_RESULT_CHARS:
        return {"truncated": True, "text": text[:HISTORY_RESULT_CHARS]}
    return result


class Agent:
    def __init__(self, llm: LLM, mcp: MCP) -> None:
        self.llm, self.mcp = llm, mcp
        self._specs: dict[str, dict] = {}

    # ---------- documents ----------

    async def ingest_document(self, s: Session, image_id: str, doc_type: str) -> dict:
        """Read an uploaded photo via the MCP extract_document tool and keep its fields in the session."""
        res = await self.mcp.call("extract_document", {"image_id": image_id, "doc_type": doc_type,
                                                       "service_id": s.service_id})
        if "error" not in res:
            s.documents[doc_type] = {k: res.get(k) for k in (
                "image_id", "fields", "confidence", "low_confidence", "doc_type_matches", "is_specimen",
                "legibility", "missing")}
            if s.stage in ("start", "collecting_answers"):
                s.stage = "collecting_documents"
        return res

    # ---------- tool dispatch ----------

    async def _spec(self, service_id: str) -> dict:
        if service_id not in self._specs:
            import httpx
            async with httpx.AsyncClient(base_url=config.GOVAPI_URL, timeout=10) as http:
                r = await http.get(f"/services/{service_id}")
            r.raise_for_status()
            self._specs[service_id] = r.json()["spec"]
        return self._specs[service_id]

    async def make_pdf(self, s: Session) -> dict:
        if not s.service_id:
            return {"error": "no_service", "message": "Call set_service first."}
        spec = await self._spec(s.service_id)
        name = (s.application or {}).get("id") or f"draft-{s.id}"
        path = pdf.render_application(spec, s.answers, s.document_fields(), s.application, s.last_precheck,
                                      config.OUTPUT_DIR / f"{name}.pdf")
        s.pdf_url = f"/pdf/{path.stem}"
        return {"pdf_url": s.pdf_url}

    async def _set_service(self, s: Session, service_id: str, already_have: bool, events: list[dict]) -> dict:
        """Choose a service. A missing prerequisite (widow pension -> income certificate) switches to the
        prerequisite first and remembers the goal, so the chain does not depend on the model."""
        try:
            spec = await self._spec(service_id)
        except Exception:  # noqa: BLE001
            return {"ok": False, "error": "unknown_service", "message": f"'{service_id}' is not offered; see list_services"}
        missing = [p for p in spec.get("prerequisites", [])
                   if not already_have and p not in s.prerequisite_refs and p not in s.documents]
        if missing:
            first = missing[0]
            blocker = next((c for c in spec.get("checks", []) if c.get("blocks_on_prerequisite") == first), {})
            s.goal_service, s.service_id, s.stage = service_id, first, "collecting_answers"
            events.append({"type": "prerequisite", "goal_service": service_id, "first": first,
                           "message_hi": blocker.get("fix_hi", ""), "message_en": blocker.get("fix_en", "")})
            return {"ok": True, "service_id": first, "goal_service": service_id, "switched_because": "prerequisite_missing",
                    "message_hi": blocker.get("fix_hi", ""), "message_en": blocker.get("fix_en", ""),
                    "instruction": f"Tell the citizen kindly that {first} is needed first (use message_hi), then ask "
                                   f"its first question. If they say they already have it, call set_service again "
                                   f"with service_id={service_id} and already_have_prerequisites=true."}
        s.service_id, s.stage = service_id, "collecting_answers"
        if s.goal_service == service_id:
            s.goal_service = None
        return {"ok": True, "service_id": service_id}

    async def dispatch(self, s: Session, name: str, args: dict, events: list[dict]) -> dict:
        args = dict(args or {})
        if name == "set_service":
            return await self._set_service(s, args.get("service_id") or "", bool(args.get("already_have_prerequisites")),
                                           events)
        if name == "save_answers":
            new = {k: v for k, v in (args.get("answers") or {}).items() if v not in (None, "")}
            renamed: dict[str, str] = {}
            if s.service_id:  # map made-up keys (father_name, pincode) to the spec's question keys
                questions = (await self._spec(s.service_id)).get("questions", [])
                new, renamed = map_answer_keys(new, [q["key"] for q in questions])
                new = normalize_choices(new, questions)
            s.answers.update(new)
            events.append({"type": "answers", "answers": s.answers})
            return {"ok": True, "saved": sorted(new), "renamed": renamed, "answers": s.answers}
        if name == "correct_document_field":
            doc = s.documents.setdefault(args["doc_id"], {"fields": {}, "low_confidence": []})
            doc.setdefault("fields", {})[args["field"]] = args["value"]
            doc["low_confidence"] = [f for f in doc.get("low_confidence", []) if f != args["field"]]
            events.append({"type": "document", "doc_id": args["doc_id"], "document": doc})
            return {"ok": True, "doc_id": args["doc_id"], "fields": doc["fields"]}
        if name == "generate_application_pdf":
            res = await self.make_pdf(s)
            if "pdf_url" in res:
                events.append({"type": "pdf", "url": res["pdf_url"]})
            return res

        # MCP tools, with session-filled arguments.
        service = name.split("__")[0] if "__" in name else None
        if name.endswith("__questions"):
            args.setdefault("answered_keys", sorted(s.answers))
        if name.endswith(FILLED_ACTIONS):
            args["answers"] = s.answers | (args.get("answers") or {})
            args["documents"] = s.document_fields() | (args.get("documents") or {})
            if name.endswith(("__precheck", "__submit")):
                args["prerequisite_refs"] = s.prerequisite_refs | (args.get("prerequisite_refs") or {})
            if name.endswith("__submit"):
                aadhaar = s.document_fields().get("aadhaar", {})
                args.setdefault("applicant_name", s.answers.get("applicant_name") or aadhaar.get("name") or "")
                args.setdefault("mobile", s.answers.get("mobile"))
                args.setdefault("language", s.lang)
        if name == "extract_document":
            args.setdefault("service_id", s.service_id)

        result = await self.mcp.call(name, args)

        if name.endswith("__required_documents"):
            have = set(s.documents)
            for d in result.get("documents", []):
                d["have"] = d["id"] in have or any(m["id"] in have for m in d.get("one_of") or [])
            events.append({"type": "checklist", "service_id": service, "documents": result.get("documents", [])})
            if s.stage in ("start", "collecting_answers"):
                s.stage = "collecting_documents"
        elif name.endswith("__precheck") and "issues" in result:
            s.last_precheck = result
            s.stage = "ready" if result.get("ok") else "prechecking"
            events.append({"type": "issues", "service_id": service, "ok": result.get("ok"),
                           "issues": [i for i in result["issues"] if i["code"] not in
                                      ("missing_answer", "missing_field")]})
        elif name.endswith("__submit") and result.get("submitted"):
            s.application, s.stage = result["application"], "submitted"
            pdf_res = await self.make_pdf(s)
            result["pdf_url"] = pdf_res.get("pdf_url")
            if s.goal_service and s.goal_service != service:
                result["goal_service"] = s.goal_service
                result["instruction"] = (f"This was the prerequisite for {s.goal_service}. Tell the citizen that once this "
                                         f"certificate is issued, Kaagaz will help with {s.goal_service} using it.")
            events.append({"type": "application", "application": {
                k: result["application"].get(k) for k in ("id", "status", "status_hi", "service_id")},
                "next_steps": result.get("next_steps"), "pdf_url": result["pdf_url"],
                "goal_service": result.get("goal_service")})
        elif name == "resolve_location":
            events.append({"type": "location", "location": {k: result.get(k) for k in (
                "district", "subdistrict", "village", "village_candidates", "needs_choice")}})
        elif name == "get_application_status" and result.get("found"):
            events.append({"type": "status", "status": result})
        elif name == "extract_document" and "error" not in result:
            events.append({"type": "document", "doc_id": result.get("doc_type"), "document": result})
        return result

    # ---------- the turn ----------

    def _history(self, s: Session, turn_start: int) -> list[dict]:
        """Earlier turns keep only what was said (their [STATE] is stale, their tool calls are done);
        the current turn is sent in full. The current [STATE] block carries everything saved."""
        past = []
        for m in s.history[:turn_start - 1]:
            if m["role"] == "user":
                text = "\n".join(line for line in m["text"].split("\n") if not line.startswith(("[STATE]", "[UPLOAD]")))
                past.append({"role": "user", "text": text or "(documents sent)"})
            elif m["role"] == "assistant" and m.get("text") and not m.get("tool_calls"):
                past.append({"role": "assistant", "text": m["text"], "tool_calls": []})
        return past[-PAST_MESSAGES:] + s.history[turn_start - 1:]

    async def _tools(self, s: Session) -> list[dict]:
        """Tools for this turn: other services' tools are hidden once a service is chosen."""
        tools = []
        for t in await self.mcp.list_tools():
            if t["name"] in BACKEND_ONLY_TOOLS:
                continue
            svc = t["name"].split("__")[0] if "__" in t["name"] else None
            if svc and s.service_id and svc != s.service_id and s.stage != "submitted":
                continue
            tools.append(slim(t))
        return LOCAL_TOOLS + tools

    async def capture_answers(self, s: Session, text: str, events: list[dict], calls_made: list[dict]) -> list[str]:
        """Forced, small extraction call: every fact the citizen just said goes into the session,
        under the spec's question keys, whatever the conversation model decides to do afterwards."""
        if type(self.llm).__name__ not in FORCED_TOOL_PROVIDERS:
            return []
        try:
            questions = (await self._spec(s.service_id)).get("questions", [])
        except Exception:  # noqa: BLE001
            return []
        keys = "\n".join(f"- {q['key']} ({q.get('type', 'string')}"
                         + (f": {', '.join(q['options'])}" if q.get("options") else "") + f"): {q.get('ask_en', '')}"
                         for q in questions)
        last_question = next((m["text"] for m in reversed(s.history[:-1]) if m["role"] == "assistant" and m.get("text")), "")
        system = ("Extract the facts the citizen stated, for a government application form. Call save_answers once, "
                  "with ONLY these keys (skip anything not stated; never guess):\n" + keys +
                  "\nNumbers as numbers (rupees as plain integers), yes/no as true/false, dates as YYYY-MM-DD, choice "
                  "keys must use one of the listed options. Keep names exactly as said (Devanagari is fine). "
                  "If nothing relevant was said, call save_answers with an empty object.")
        msgs = [{"role": "user", "text": f"Question the citizen was answering: {last_question}\nCitizen said: {text}"}]
        try:
            async with asyncio.timeout(20):
                reply = await self.llm.complete(system, msgs, [LOCAL_TOOLS[1]], force_tool="save_answers")
        except Exception as e:  # noqa: BLE001 - the main turn can still save answers itself
            log.warning("answer capture failed: %s", e)
            return []
        saved: list[str] = []
        for call in reply.tool_calls:
            if call["name"] == "save_answers" and call["args"].get("answers"):
                res = await self.dispatch(s, "save_answers", call["args"], events)
                saved += res.get("saved", [])
                calls_made.append({"name": "save_answers", "ok": True})
        return saved

    async def outcome_phrase(self, s: Session, events: list[dict]) -> str | None:
        """What to say after a submission or a precheck in this turn, built only from tool results."""
        hi = s.lang != "en"
        if app := next((e for e in events if e["type"] == "application"), None):
            a, steps = app["application"], app.get("next_steps") or {}
            try:
                spec = await self._spec(a.get("service_id") or s.service_id)
            except Exception:  # noqa: BLE001
                spec = {}
            fee, days = steps.get("fee_inr"), steps.get("sla_days")
            fee = int(fee) if isinstance(fee, float) and fee.is_integer() else fee
            if hi:
                text = f"आपका आवेदन सही तरीके से तैयार है और जमा हो गया। आवेदन संख्या {a['id']}।"
                if fee is not None:
                    text += f" फ़ीस {fee} रुपये।"
                if spec.get("authority_hi") or steps.get("authority"):
                    text += f" यह {spec.get('authority_hi') or steps.get('authority')} के पास जाएगा।"
                if days:
                    text += f" लगभग {days} दिन में प्रमाण पत्र मिलना चाहिए।"
            else:
                text = f"Your application is correctly prepared and submitted. Application number {a['id']}."
                if fee is not None:
                    text += f" Fee: {fee} rupees."
                if steps.get("authority"):
                    text += f" It goes to the {steps['authority']}."
                if days:
                    text += f" Expect the certificate in about {days} days."
            if goal := app.get("goal_service"):
                try:
                    goal_name = (await self._spec(goal)).get("name_hi" if hi else "name", goal)
                except Exception:  # noqa: BLE001
                    goal_name = goal
                text += (f" प्रमाण पत्र बनते ही हम {goal_name} का आवेदन करेंगे।" if hi else
                         f" Once it is issued, we will apply for {goal_name}.")
            return text
        if issues_ev := next((e for e in reversed(events) if e["type"] == "issues"), None):
            real = [i for i in issues_ev["issues"] if i["code"] not in COLLECTION_CODES]
            if not real:
                pending = [i for i in (s.last_precheck or {}).get("issues", []) if i["code"] == "missing_answer"]
                if pending:  # an answer is still missing: ask exactly that, from the spec
                    s.stage = "collecting_answers"
                    return pending[0]["details"].get("ask_hi" if hi else "ask_en") or None
                if any(i["code"] == "missing_document" for i in issues_ev["issues"]):
                    return None  # documents still to come
                return ALL_OK["hi" if hi else "en"] if issues_ev.get("ok") else None
            first = real[0]
            text = first.get("fix_hi" if hi else "fix_en") or first.get("message_en", "")
            if len(real) > 1:
                text += (f" इसके अलावा {len(real) - 1} और बात है, वह भी बताऊँगा।" if hi else
                         f" There {'is' if len(real) == 2 else 'are'} {len(real) - 1} more thing(s); I will explain next.")
            return text
        return None

    async def next_step_phrase(self, s: Session, events: list[dict]) -> str | None:
        """The first required question still unanswered; when none is left, the document checklist."""
        hi = s.lang != "en"
        try:
            questions = (await self._spec(s.service_id)).get("questions", [])
        except Exception:  # noqa: BLE001
            return None
        for q in questions:
            if q.get("required", True) and q["key"] not in s.answers:
                return q.get("ask_hi" if hi else "ask_en") or None
        if not any(e["type"] == "checklist" for e in events):
            await self.dispatch(s, f"{s.service_id}__required_documents", {}, events)
        checklist = next((e for e in events if e["type"] == "checklist"), None)
        return checklist_phrase(checklist["documents"], "hi" if hi else "en") if checklist else None

    async def fallback_reply(self, s: Session, events: list[dict]) -> str:
        """When the model is unavailable, answer from what the tools already decided this turn."""
        hi = s.lang != "en"
        by_type = {e["type"]: e for e in events}
        if st := by_type.get("status"):  # "where is my application?" was already answered by the tool
            return status_phrase(st["status"], "hi" if hi else "en")
        if s.stage == "submitted" and s.application:  # after submission: never go back to questions
            res = await self.dispatch(s, "get_application_status", {"application_id": s.application["id"]}, events)
            if res.get("found"):
                return status_phrase(res, "hi" if hi else "en")
        missing_required: list[dict] = []
        if s.service_id:
            try:
                questions = (await self._spec(s.service_id)).get("questions", [])
                missing_required = [q for q in questions if q.get("required", True) and q["key"] not in s.answers]
            except Exception:  # noqa: BLE001
                pass
        # Documents arrived but nobody checked them yet: run the deterministic precheck ourselves.
        if s.service_id and s.documents and "issues" not in by_type and "application" not in by_type \
                and by_type.get("document"):
            try:
                await self.dispatch(s, f"{s.service_id}__precheck", {}, events)
                by_type = {e["type"]: e for e in events}
            except Exception:  # noqa: BLE001
                pass
        # Questions are done: next step is the documents, not optional questions.
        if s.service_id and not missing_required and not s.documents and "checklist" not in by_type:
            try:
                await self.dispatch(s, f"{s.service_id}__required_documents", {}, events)
                by_type = {e["type"]: e for e in events}
            except Exception:  # noqa: BLE001
                pass
        if (pre := by_type.get("prerequisite")) and missing_required:
            return f"{pre['message_hi' if hi else 'message_en']} {missing_required[0].get('ask_hi' if hi else 'ask_en', '')}".strip()
        if app := by_type.get("application"):
            return (f"आपका आवेदन जमा हो गया। आवेदन संख्या {app['application']['id']}।" if hi else
                    f"Your application is submitted. Application number {app['application']['id']}.")
        if issues := by_type.get("issues"):
            real = [i for i in issues["issues"] if i["code"] not in ("missing_document", "missing_answer")]
            if real:
                first = real[0]
                return first.get("fix_hi" if hi else "fix_en") or first.get("message_en", "")
            return ALL_OK["hi" if hi else "en"]
        if checklist := by_type.get("checklist"):
            if phrase := checklist_phrase(checklist["documents"], "hi" if hi else "en"):
                return phrase
        if missing_required:  # only required questions; optional ones are never worth a turn
            return missing_required[0].get("ask_hi" if hi else "ask_en") or FALLBACK_REPLY["hi" if hi else "en"]
        return FALLBACK_REPLY["hi" if hi else "en"]

    async def run_turn(self, s: Session, text: str, uploads: list[dict] | None = None) -> dict:
        started = time.time()
        events: list[dict] = []
        notes: list[str] = []
        for up in uploads or []:
            res = await self.ingest_document(s, up["image_id"], up["doc_type"])
            if "error" in res:
                notes.append(f"[UPLOAD] {up['doc_type']} photo could not be read: {res.get('message_en', res['error'])}")
            else:
                events.append({"type": "document", "doc_id": up["doc_type"], "document": s.documents[up["doc_type"]]})
                notes.append(f"[UPLOAD] The citizen sent a photo of {up['doc_type']}. Fields read: "
                             + json.dumps(res["fields"], ensure_ascii=False)
                             + (f". Confirm with the citizen: {res['low_confidence']}" if res.get("low_confidence") else "")
                             + ("" if res.get("doc_type_matches") is not False else
                                f". It does NOT look like a {up['doc_type']} (looks like {res.get('doc_type_detected')}); ask."))
        extra = {}
        if s.service_id:
            try:
                questions = (await self._spec(s.service_id)).get("questions", [])
                extra = {"question_keys": [q["key"] for q in questions],
                         "missing_required": [q["key"] for q in questions
                                              if q.get("required", True) and q["key"] not in s.answers]}
            except Exception:  # noqa: BLE001 - state without hints is still usable
                pass
        content = "\n".join([s.state_block(extra), *notes, text or "(the citizen sent documents)"])
        s.history.append({"role": "user", "text": content})
        turn_start = len(s.history)

        tools = await self._tools(s)
        system = PROMPT.replace("{lang_name}", LANG_NAME.get(s.lang, LANG_NAME["hi"]))
        calls_made: list[dict] = []
        reply_text, model = None, ""
        saved_keys: list[str] = []
        captured_for = s.service_id
        if text and s.service_id and s.stage in ("collecting_answers", "collecting_documents"):
            saved_keys = await self.capture_answers(s, text, events, calls_made)
        try:
            async with asyncio.timeout(config.TURN_TIMEOUT):
                for step in range(config.MAX_TOOL_CALLS + 1):
                    allow_tools = step < config.MAX_TOOL_CALLS
                    reply = await self.llm.complete(system, self._history(s, turn_start), tools if allow_tools else [])
                    model = reply.model
                    s.history.append({"role": "assistant", "text": reply.text, "tool_calls": reply.tool_calls,
                                      "native": reply.native})
                    if not reply.tool_calls:
                        reply_text = reply.text
                        break
                    for call in reply.tool_calls:
                        try:
                            result = await self.dispatch(s, call["name"], call["args"], events)
                        except Exception as e:  # noqa: BLE001 - report to the model, keep the turn alive
                            log.exception("tool %s failed", call["name"])
                            result = {"error": type(e).__name__, "message": str(e)[:300]}
                        calls_made.append({"name": call["name"], "ok": "error" not in result})
                        s.history.append({"role": "tool", "id": call["id"], "name": call["name"],
                                          "result": compact(call["name"], result)})
        except Exception as e:  # noqa: BLE001 - timeout or all providers down: answer anyway
            log.warning("turn failed: %s: %s", type(e).__name__, e)
            # Drop this turn's half-finished tool calls so the history stays valid for the next turn.
            # (Their effects on the session - answers, documents, precheck - are kept.)
            del s.history[turn_start:]
            events.append({"type": "error", "message": str(e)[:200]})

        if text and s.service_id and s.service_id != captured_for:
            # The service was chosen during this turn: the first message often holds answers too (purpose).
            saved_keys += await self.capture_answers(s, text, events, calls_made)
        reply_text = speakable(reply_text) if reply_text else None
        # Outcomes are spoken from the tools, never from the model (it once invented a fee).
        if outcome := await self.outcome_phrase(s, events):
            reply_text = outcome
        # Interview turns where the citizen gave information: the next question comes from the spec, not the
        # model (one question, never a repeat or an optional one, and its audio is pre-rendered).
        elif reply_text and (saved_keys or any(c["name"] == "save_answers" for c in calls_made)) \
                and not any(e["type"] == "location" and e["location"].get("needs_choice") for e in events) \
                and s.service_id and s.stage == "collecting_answers":
            if nxt := await self.next_step_phrase(s, events):
                reply_text = nxt
        pre = next((e for e in events if e["type"] == "prerequisite"), None)
        if reply_text and pre and (msg := pre.get("message_hi" if s.lang != "en" else "message_en")):
            try:  # the citizen must hear why we start with a different certificate
                name = (await self._spec(pre["first"])).get("name_hi" if s.lang != "en" else "name", "")
            except Exception:  # noqa: BLE001
                name = ""
            if not name or name not in reply_text:
                reply_text = f"{msg} {reply_text}"
        if not reply_text:
            reply_text = await self.fallback_reply(s, events)
            model = model or "fallback:tools"
            if s.history[-1]["role"] != "assistant" or s.history[-1].get("tool_calls"):
                s.history.append({"role": "assistant", "text": reply_text, "tool_calls": []})
        return {"reply": reply_text, "events": events, "model": model, "tool_calls": calls_made,
                "seconds": round(time.time() - started, 2), "session": s.public()}
