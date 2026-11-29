"""Generate per-service MCP tools from a RuleSpec at runtime.

Each published service gets five tools named "<service_id>__<action>":
questions, required_documents, eligibility, precheck, submit. Their input schemas are
derived from the spec (question keys become answer fields, document ids and their fields
become document fields), so the agent sees exactly what this service needs.

No `from __future__ import annotations` here: the tool functions are closures over
dynamically created Pydantic models, and their annotations must be real objects.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from fastmcp.tools import Tool
from pydantic import BaseModel, ConfigDict, Field, create_model

from common.spec import RuleSpec
from rules import engine
from rules.services import next_questions, required_documents

ACTIONS = ("questions", "required_documents", "eligibility", "precheck", "submit")
QTYPES = {"string": str, "number": float, "integer": int, "boolean": bool, "date": str, "choice": str}

SpecGetter = Callable[[str], RuleSpec]
Submitter = Callable[[dict], Awaitable[dict]]
Reporter = Callable[[str, dict, dict], Awaitable[None]]


def tool_names(service_id: str) -> list[str]:
    return [f"{service_id}__{a}" for a in ACTIONS]


def _model_name(spec_id: str, suffix: str) -> str:
    return "".join(p.title() for p in spec_id.split("_")) + suffix


def answers_model(spec: RuleSpec) -> type[BaseModel]:
    fields = {}
    for q in spec.questions:
        desc = " / ".join(filter(None, [q.ask_en, q.ask_hi]))
        if q.type == "date":
            desc += " (YYYY-MM-DD)"
        if q.options:
            desc += f" One of: {', '.join(q.options)}."
        fields[q.key] = (QTYPES[q.type] | None, Field(None, description=desc))
    return create_model(_model_name(spec.id, "Answers"), __config__=ConfigDict(extra="allow"), **fields)


def documents_model(spec: RuleSpec) -> type[BaseModel]:
    """{doc_id: {field: value}} with one optional entry per document the spec mentions."""
    doc_fields: dict[str, tuple[str, list[str]]] = {}
    for doc in spec.required_docs:
        doc_fields[doc.id] = (doc.name_en, doc.fields)
        for member in doc.one_of or []:
            doc_fields.setdefault(member, (f"{member} (accepted as {doc.id})", doc.fields))

    fields = {}
    for doc_id, (label, names) in doc_fields.items():
        doc_model = create_model(
            _model_name(spec.id, "_" + _model_name(doc_id, "Fields")),
            __config__=ConfigDict(extra="allow"),
            **{f: (Any, Field(None)) for f in names},
        )
        fields[doc_id] = (doc_model | None, Field(None, description=label or doc_id))
    return create_model(_model_name(spec.id, "Documents"), __config__=ConfigDict(extra="allow"), **fields)


def dump(model: BaseModel | dict | None) -> dict:
    if model is None:
        return {}
    data = model.model_dump(exclude_none=True) if isinstance(model, BaseModel) else dict(model)
    return {k: (dump(v) if isinstance(v, (BaseModel, dict)) else v) for k, v in data.items()}


def build_tools(spec: RuleSpec, get_spec: SpecGetter, submit: Submitter, report: Reporter) -> list[Tool]:
    """Create the five tools. They read the *current* spec at call time via get_spec."""
    sid = spec.id
    label = f"{spec.name} ({spec.name_hi})" if spec.name_hi else spec.name
    Answers, Documents = answers_model(spec), documents_model(spec)
    Refs = dict[str, dict[str, Any]]
    refs_help = ("Verified prerequisite certificates, e.g. "
                 '{"income_certificate": {"ApplicationNo": "...", "CertificateID": "..."}}.')

    def questions(answered_keys: list[str] = Field(default_factory=list, description="Keys already answered"),
                  limit: int = Field(1, ge=1, le=20, description="How many next questions to return")) -> dict:
        s = get_spec(sid)
        return next_questions(s, answered_keys, limit) | {"name_en": s.name, "name_hi": s.name_hi}

    def required_docs() -> dict:
        s = get_spec(sid)
        return {"service_id": sid, "prerequisites": s.prerequisites, "documents": required_documents(s),
                "note": "Ask for one photo per document. For one_of, any listed alternative is accepted."}

    def eligibility(answers: Answers, documents: Documents | None = None) -> dict:
        return engine.evaluate_eligibility(get_spec(sid), dump(answers), dump(documents))

    async def precheck(answers: Answers, documents: Documents,
                       prerequisite_refs: Refs | None = Field(None, description=refs_help)) -> dict:
        a, d = dump(answers), dump(documents)
        result = engine.precheck(get_spec(sid), a, d, prerequisite_refs)
        await report(sid, {"answers": a, "documents": d}, result)
        return result

    async def submit_application(
        applicant_name: str, answers: Answers, documents: Documents,
        prerequisite_refs: Refs | None = Field(None, description=refs_help),
        mobile: str | None = None, language: str = "hi",
    ) -> dict:
        s = get_spec(sid)
        a, d = dump(answers), dump(documents)
        check = engine.precheck(s, a, d, prerequisite_refs)
        if not check["ok"]:
            await report(sid, {"answers": a, "documents": d}, check)
            return {"submitted": False, "reason": "Precheck has blocking errors; fix them first.",
                    "issues": [i for i in check["issues"] if i["severity"] == "error"]}
        application = await submit({
            "service_id": sid, "applicant_name": applicant_name, "mobile": mobile,
            "answers": a, "documents": d, "prerequisite_refs": prerequisite_refs or {},
            "precheck": check, "language": language,
        })
        return {"submitted": True, "application": application,
                "next_steps": {"authority": s.authority, "fee_inr": s.fee_inr, "sla_days": s.sla_days},
                "warnings": [i for i in check["issues"] if i["severity"] == "warning"]}

    descriptions = {
        "questions": f"{label}: the next question(s) to ask the citizen, in Hindi and English. "
                     "Pass the keys already answered.",
        "required_documents": f"{label}: documents to collect (with alternatives), the fields to read "
                              "from each, and prerequisite services.",
        "eligibility": f"{label}: evaluate eligibility rules on the answers collected so far.",
        "precheck": f"{label}: run every consistency check (name/address/DOB match across documents, "
                    "document age, income, missing items, eligibility) BEFORE submitting. Returns issues "
                    "in priority order, each with a Hindi and English fix.",
        "submit": f"{label}: re-run precheck and, if there are no blocking errors, submit the application "
                  f"to {spec.authority or 'the department'}.",
    }
    fns = dict(zip(ACTIONS, (questions, required_docs, eligibility, precheck, submit_application)))
    return [Tool.from_function(fns[a], name=f"{sid}__{a}", description=descriptions[a],
                               tags={"service", sid}, meta={"service_id": sid, "spec_version": spec.version})
            for a in ACTIONS]
