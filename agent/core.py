"""One conversation turn: user text (+ uploaded documents) -> LLM with MCP tools -> reply + UI events.

The LLM talks; the tools decide. Session state lives here, so the model never has to resend
answers or document fields: calls to `<service>__precheck / __eligibility / __submit` are filled
from the session, and `<service>__questions` gets the answered keys automatically.
"""

from __future__ import annotations

import asyncio
import json
import logging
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
HISTORY_LIMIT = 40

FALLBACK_REPLY = {
    "hi": "माफ़ कीजिए, अभी जवाब देने में थोड़ी दिक्कत आ रही है। कृपया एक बार फिर बोलिए।",
    "en": "Sorry, I am having trouble answering right now. Please say that again.",
}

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
            s.answers.update(new)
            events.append({"type": "answers", "answers": s.answers})
            return {"ok": True, "saved": sorted(new), "answers": s.answers}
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

    def _history(self, s: Session) -> list[dict]:
        h = s.history[-HISTORY_LIMIT:]
        while h and h[0]["role"] != "user":  # never start on an orphaned tool result
            h = h[1:]
        return h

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
        content = "\n".join([s.state_block(), *notes, text or "(the citizen sent documents)"])
        s.history.append({"role": "user", "text": content})
        turn_start = len(s.history)

        tools = LOCAL_TOOLS + await self.mcp.list_tools()
        system = PROMPT.replace("{lang_name}", LANG_NAME.get(s.lang, LANG_NAME["hi"]))
        calls_made: list[dict] = []
        reply_text, model = None, ""
        try:
            async with asyncio.timeout(config.TURN_TIMEOUT):
                for step in range(config.MAX_TOOL_CALLS + 1):
                    allow_tools = step < config.MAX_TOOL_CALLS
                    reply = await self.llm.complete(system, self._history(s), tools if allow_tools else [])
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
                        s.history.append({"role": "tool", "id": call["id"], "name": call["name"], "result": result})
        except Exception as e:  # noqa: BLE001 - timeout or all providers down: answer anyway
            log.warning("turn failed: %s: %s", type(e).__name__, e)
            # Drop this turn's half-finished tool calls so the history stays valid for the next turn.
            del s.history[turn_start:]
            events.append({"type": "error", "message": str(e)[:200]})

        if not reply_text:
            reply_text = FALLBACK_REPLY.get(s.lang, FALLBACK_REPLY["hi"])
            if s.history[-1]["role"] != "assistant" or s.history[-1].get("tool_calls"):
                s.history.append({"role": "assistant", "text": reply_text, "tool_calls": []})
        return {"reply": reply_text, "events": events, "model": model, "tool_calls": calls_made,
                "seconds": round(time.time() - started, 2), "session": s.public()}
