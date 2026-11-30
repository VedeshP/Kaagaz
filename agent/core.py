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

from . import config, pdf
from .llm import LLM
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


def checklist_phrase(documents: list[dict], lang: str = "hi") -> str | None:
    """'Now send photos of: ...' for documents not received yet (None if nothing is missing)."""
    hi = lang != "en"
    missing = [d["name_hi" if hi else "name_en"] for d in documents if not d.get("have") and not d.get("optional")]
    if not missing:
        return None
    return ("अब इन कागज़ों की फ़ोटो भेजिए: " if hi else "Now send photos of: ") + ", ".join(missing) + ("।" if hi else ".")

LOCAL_TOOLS = [
    {"name": "set_service", "description": "Remember which service the citizen is applying for (an id from list_services).",
     "input_schema": {"type": "object", "properties": {"service_id": {"type": "string"}}, "required": ["service_id"]}},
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
    text = re.sub(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+", "", text)  # list markers
    text = re.sub(r"[*`#]+", "", text)  # markdown emphasis / code / headings
    text = re.sub(r"\(\s*\)|“\s*”|\"\s*\"", "", text)  # brackets/quotes left empty
    text = re.sub(r"[ \t]*\n+[ \t]*", " ", text)
    return re.sub(r"\s{2,}", " ", text).strip()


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

    async def dispatch(self, s: Session, name: str, args: dict, events: list[dict]) -> dict:
        args = dict(args or {})
        if name == "set_service":
            s.service_id, s.stage = args.get("service_id"), "collecting_answers"
            return {"ok": True, "service_id": s.service_id}
        if name == "save_answers":
            new = {k: v for k, v in (args.get("answers") or {}).items() if v not in (None, "")}
            renamed: dict[str, str] = {}
            if s.service_id:  # map made-up keys (father_name, pincode) to the spec's question keys
                keys = [q["key"] for q in (await self._spec(s.service_id)).get("questions", [])]
                new, renamed = map_answer_keys(new, keys)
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
            events.append({"type": "application", "application": {
                k: result["application"].get(k) for k in ("id", "status", "status_hi", "service_id")},
                "next_steps": result.get("next_steps"), "pdf_url": result["pdf_url"]})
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

    async def fallback_reply(self, s: Session, events: list[dict]) -> str:
        """When the model is unavailable, answer from what the tools already decided this turn."""
        hi = s.lang != "en"
        by_type = {e["type"]: e for e in events}
        missing_required: list[str] = []
        if s.service_id:
            try:
                questions = (await self._spec(s.service_id)).get("questions", [])
                missing_required = [q["key"] for q in questions
                                    if q.get("required", True) and q["key"] not in s.answers]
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
        if s.service_id:
            try:
                q = await self.mcp.call(f"{s.service_id}__questions", {"answered_keys": sorted(s.answers)})
                if q.get("next"):
                    return q["next"][0]["ask_hi" if hi else "ask_en"]
            except Exception:  # noqa: BLE001
                pass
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

        reply_text = speakable(reply_text) if reply_text else None
        if not reply_text:
            reply_text = await self.fallback_reply(s, events)
            model = model or "fallback:tools"
            if s.history[-1]["role"] != "assistant" or s.history[-1].get("tool_calls"):
                s.history.append({"role": "assistant", "text": reply_text, "tool_calls": []})
        return {"reply": reply_text, "events": events, "model": model, "tool_calls": calls_made,
                "seconds": round(time.time() - started, 2), "session": s.public()}
