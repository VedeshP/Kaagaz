"""Service-level helpers built on a RuleSpec: next questions, document list, prerequisite chain."""

from __future__ import annotations

from typing import Any

from common.spec import RuleSpec


def next_questions(spec: RuleSpec, answered_keys: list[str] | set[str], limit: int = 1) -> dict:
    """The next unanswered question(s), required ones first, in spec order."""
    answered = set(answered_keys or [])
    pending = [q for q in spec.questions if q.key not in answered]
    pending.sort(key=lambda q: not q.required)  # stable: keeps spec order within each group
    return {
        "service_id": spec.id,
        "remaining": len(pending),
        "remaining_required": sum(q.required for q in pending),
        "next": [q.model_dump(include={"key", "type", "ask_hi", "ask_en", "options", "required"})
                 for q in pending[:limit]],
        "done": not any(q.required for q in pending),
    }


def required_documents(spec: RuleSpec) -> list[dict[str, Any]]:
    """Documents to collect. one_of groups list their alternatives.

    A document that exists only as an optional alternative (salary_slip inside income_proof) is not
    listed again on its own; a required document that is also an alternative elsewhere (aadhaar as
    age proof) is. Alternatives a spec does not declare (birth_certificate) get a generic entry.
    """
    members = {m for d in spec.required_docs for m in (d.one_of or [])}
    by_id = {d.id: d for d in spec.required_docs}
    out = []
    for d in spec.required_docs:
        if d.id in members and d.optional:
            continue
        item = d.model_dump(include={"id", "name_hi", "name_en", "fields", "optional", "verify_via"})
        if d.one_of:
            item["one_of"] = [by_id[m].model_dump(include={"id", "name_hi", "name_en", "fields"}) if m in by_id
                              else {"id": m, "name_en": m.replace("_", " ").capitalize(), "name_hi": "", "fields": []}
                              for m in d.one_of]
        out.append(item)
    return out


def resolve_prerequisites(service_id: str, specs: dict[str, RuleSpec],
                          held: list[str] | set[str] | None = None) -> dict:
    """Ordered list of services to complete (prerequisites first, target last).

    `held` = service ids whose certificate the citizen already has. Unknown prerequisite
    ids (not published) are reported in `unavailable`. Cycles raise ValueError.
    """
    held = set(held or [])
    if service_id not in specs:
        raise KeyError(service_id)
    order: list[str] = []
    unavailable: list[str] = []
    visiting: set[str] = set()

    def visit(sid: str) -> None:
        if sid in order or sid in held and sid != service_id:
            return
        if sid in visiting:
            raise ValueError(f"prerequisite cycle at '{sid}'")
        if sid not in specs:
            if sid not in unavailable:
                unavailable.append(sid)
            return
        visiting.add(sid)
        for pre in specs[sid].prerequisites:
            visit(pre)
        visiting.discard(sid)
        order.append(sid)

    visit(service_id)
    steps = [{"service_id": s, "name_en": specs[s].name, "name_hi": specs[s].name_hi,
              "sla_days": specs[s].sla_days, "fee_inr": specs[s].fee_inr} for s in order]
    return {"target": service_id, "steps": steps, "first": order[0] if order else service_id,
            "held": sorted(held), "unavailable": unavailable}
