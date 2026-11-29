"""Service rule spec: the contract between a government department and Kaagaz.

A spec describes one government service declaratively: what to ask the citizen, which
documents to collect, which consistency checks to run and which eligibility rules apply.
govapi validates every upload with `RuleSpec`; mcp_server turns published specs into tools.

Canonical field names follow the researched specs in `specs/`. The shorter names used in the
master plan (section 6) are accepted as aliases, so both styles validate:

| master plan              | canonical                                          |
|--------------------------|----------------------------------------------------|
| `name_en`                | `name`                                             |
| question `choices`       | `options`                                          |
| question type `text`/`bool` | `string` / `boolean`                            |
| check `refs`             | `docs` / `fields` / `field` + `compare_to` (by type) |
| check `max_age_months`   | `max_age_days` (months × 30)                       |
| rule severity `block`/`warn` | `error` / `warning`                            |

See `specs/SCHEMA.md` for the field reference.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

CheckType = Literal["name_match", "address_match", "field_present", "field_equals",
                    "dob_match", "doc_recency", "value_range"]
Op = Literal["<=", "<", ">=", ">", "==", "!=", "in", "not_in"]
ID_PATTERN = r"^[a-z][a-z0-9_]*$"

SIMILARITY_CHECKS = {"name_match", "address_match"}
FIELD_LIST_CHECKS = {"field_present", "field_equals", "dob_match"}


class _Base(BaseModel):
    # Extra keys are kept so spec authors can add metadata (notes, portal, appeal...).
    model_config = ConfigDict(extra="allow")


class Question(_Base):
    key: str = Field(pattern=ID_PATTERN)
    type: Literal["string", "number", "integer", "boolean", "date", "choice"] = "string"
    ask_en: str = ""
    ask_hi: str = ""
    options: list[str] | None = None
    required: bool = True

    @model_validator(mode="before")
    @classmethod
    def _aliases(cls, data: Any) -> Any:
        if isinstance(data, dict):
            data = dict(data)
            if "choices" in data and "options" not in data:
                data["options"] = data.pop("choices")
            data["type"] = {"text": "string", "bool": "boolean"}.get(data.get("type"), data.get("type", "string"))
        return data


class RequiredDoc(_Base):
    id: str = Field(pattern=ID_PATTERN)
    name_en: str = ""
    name_hi: str = ""
    fields: list[str] = []
    one_of: list[str] | None = None  # any one of these doc ids satisfies the requirement
    optional: bool = False
    verify_via: str | None = None  # e-District doctype (incer, dtcer...) that can verify it


class Check(_Base):
    type: CheckType
    # Field refs: "<doc_id>.<field>" or "answers.<key>". A bare doc id means its default
    # field ("name" for name_match, "address" for address_match). A one_of group id
    # (e.g. income_proof) resolves to whichever member doc was supplied.
    docs: list[str] = []
    fields: list[str] = []
    field: str | None = None  # doc_recency / value_range
    value: Any = None  # field_equals: expected value
    threshold: float | None = None  # 0-100 similarity; defaults per check type
    allow_initials: bool = False  # name_match: "Ramesh K. Verma" ~ "Ramesh Kumar Verma" -> warning
    match_any_member: bool = False  # name_match: also accept any name in that doc's `members`
    max_age_days: int | None = None  # doc_recency
    compare_to: str | None = None  # value_range
    tolerance_pct: float = 0  # value_range
    blocks_on_prerequisite: str | None = None  # failure means this prerequisite service is missing
    severity: Literal["error", "warning"] = "error"
    # Fix texts may use {a} / {b} (the compared values) and {date}.
    fix_en: str = ""
    fix_hi: str = ""

    @model_validator(mode="before")
    @classmethod
    def _aliases(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        refs = data.pop("refs", None)
        kind = data.get("type")
        if refs:
            if kind in SIMILARITY_CHECKS:
                data.setdefault("docs", refs)
            elif kind in FIELD_LIST_CHECKS:
                data.setdefault("fields", refs)
            elif kind == "doc_recency":
                data.setdefault("field", refs[0])
            elif kind == "value_range":
                data.setdefault("field", refs[0])
                if len(refs) > 1:
                    data.setdefault("compare_to", refs[1])
        if "max_age_months" in data and data.get("max_age_days") is None:
            data["max_age_days"] = int(data.pop("max_age_months")) * 30
        return data

    @model_validator(mode="after")
    def _required_keys(self) -> Check:
        if self.type in SIMILARITY_CHECKS and len(self.docs) < 2:
            raise ValueError(f"{self.type} needs at least two refs in `docs`")
        if self.type in FIELD_LIST_CHECKS and not self.fields:
            raise ValueError(f"{self.type} needs `fields`")
        if self.type == "doc_recency" and (not self.field or self.max_age_days is None):
            raise ValueError("doc_recency needs `field` and `max_age_days` (or `max_age_months`)")
        if self.type == "value_range" and (not self.field or not self.compare_to):
            raise ValueError("value_range needs `field` and `compare_to`")
        return self


class Rule(_Base):
    field: str  # an answers key, or "<doc_id>.<field>"
    op: Op
    value: Any
    severity: Literal["error", "warning"] = "error"  # warning: reported, never blocks
    message_en: str = ""
    message_hi: str = ""

    @model_validator(mode="before")
    @classmethod
    def _aliases(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("severity") in ("block", "warn"):
            data = dict(data) | {"severity": {"block": "error", "warn": "warning"}[data["severity"]]}
        return data


class FormField(_Base):
    key: str
    label_en: str = ""
    label_hi: str = ""
    # "answer" (same key), "answer:<key>", or "doc:<doc_id>.<field>"
    source: str = "answer"


class RuleSpec(_Base):
    id: str = Field(pattern=ID_PATTERN)
    name: str
    name_hi: str = ""
    state: str = "UP"
    authority: str = ""
    department: str = ""
    version: int = 1
    description: str = ""
    sla_days: int | None = None
    fee_inr: float | None = None
    source_urls: list[str] = []
    issues_certificate: str | None = None  # e-District doctype issued on approval (incer...)
    prerequisites: list[str] = []
    questions: list[Question] = []
    required_docs: list[RequiredDoc] = []
    checks: list[Check] = []
    # Checks of types this engine version may not know; known ones run, unknown are skipped.
    extra_checks: list[dict[str, Any]] = []
    eligibility: list[Rule] = []
    form_fields: list[FormField] = []

    @model_validator(mode="before")
    @classmethod
    def _aliases(cls, data: Any) -> Any:
        if isinstance(data, dict) and "name" not in data and "name_en" in data:
            data = dict(data) | {"name": data["name_en"]}
        return data

    @model_validator(mode="after")
    def _consistency(self) -> RuleSpec:
        keys = [q.key for q in self.questions]
        if len(keys) != len(set(keys)):
            raise ValueError("question keys must be unique")
        doc_ids = [d.id for d in self.required_docs]
        if len(doc_ids) != len(set(doc_ids)):
            raise ValueError("required_docs ids must be unique")
        if self.id in self.prerequisites:
            raise ValueError("a service cannot be its own prerequisite")
        return self

    @property
    def name_en(self) -> str:
        return self.name


# Backwards-compatible name used by the research prototype.
ServiceSpec = RuleSpec


def parse_spec(text: str) -> RuleSpec:
    """Parse YAML or JSON text (JSON is valid YAML) into a validated spec."""
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise ValueError("spec must be a YAML/JSON mapping")
    return RuleSpec.model_validate(data)


def load_spec_file(path: str | Path) -> RuleSpec:
    return parse_spec(Path(path).read_text(encoding="utf-8"))


def load_specs_dir(path: str | Path) -> dict[str, RuleSpec]:
    specs = {}
    for f in sorted(Path(path).glob("*.y*ml")):
        spec = load_spec_file(f)
        specs[spec.id] = spec
    return specs
