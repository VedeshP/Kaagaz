"""[PROPOSED] Spec registry: departments upload, validate, version and publish rule specs.

The MCP server polls `GET /services` (published only) and turns each spec into tools.
"""

from __future__ import annotations

import json
from typing import Any, Literal

import yaml
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ValidationError

from common.spec import RuleSpec

from . import db

router = APIRouter(tags=["PROPOSED: service rule registry"])

# JSON schema of a rule spec; its $defs are merged into the app's OpenAPI components.
SPEC_SCHEMA = RuleSpec.model_json_schema(ref_template="#/components/schemas/{model}")
SPEC_SCHEMA_DEFS = SPEC_SCHEMA.pop("$defs", {})


class ServiceOut(BaseModel):
    id: str
    name: str
    name_hi: str = ""
    authority: str = ""
    status: Literal["draft", "published"]
    version: int
    updated_at: str
    published_at: str | None = None
    spec: dict[str, Any]


class SpecUploadResult(BaseModel):
    id: str
    version: int
    status: Literal["draft", "published"]
    result: Literal["created", "updated", "unchanged"]


class ValidationResult(BaseModel):
    valid: bool
    id: str | None = None
    errors: list[dict[str, Any]] = []
    spec: dict[str, Any] | None = None


# ---------- validation ----------

def validate_text(text: str) -> tuple[RuleSpec | None, list[dict]]:
    """Parse YAML/JSON and validate. Returns (spec, field-level errors)."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        loc = [f"line {mark.line + 1}", f"column {mark.column + 1}"] if mark else []
        return None, [{"loc": loc, "msg": f"YAML syntax error: {getattr(e, 'problem', e)}", "type": "yaml"}]
    if not isinstance(data, dict):
        return None, [{"loc": [], "msg": "Spec must be a YAML/JSON mapping", "type": "type"}]
    try:
        return RuleSpec.model_validate(data), []
    except ValidationError as e:
        return None, [{"loc": [str(p) for p in err["loc"]], "msg": err["msg"], "type": err["type"]}
                      for err in e.errors()]


# ---------- storage ----------

def save_spec(spec: RuleSpec, source_yaml: str | None = None, publish: bool | None = None) -> SpecUploadResult:
    """Store a new version (unless identical to the latest). Keeps the current status
    unless `publish` is given; a brand-new service starts as draft."""
    body = spec.model_dump(mode="json", exclude={"version"})
    with db.connect() as c:
        row = c.execute("SELECT * FROM services WHERE id=?", (spec.id,)).fetchone()
        status = row["status"] if row else "draft"
        if publish is not None:
            status = "published" if publish else "draft"
        ts = db.now()
        if row and {k: v for k, v in json.loads(row["spec"]).items() if k != "version"} == body:
            result, version = "unchanged", row["version"]
        else:
            result = "updated" if row else "created"
            version = max(spec.version, row["version"] + 1) if row else spec.version
        # published_at moves when a service goes live or a live service gets a new version.
        if status != "published":
            published_at = None
        elif row and row["status"] == "published" and row["version"] == version:
            published_at = row["published_at"]
        else:
            published_at = ts
        data = body | {"version": version}
        c.execute(
            "INSERT OR REPLACE INTO services (id, status, version, spec, source_yaml, updated_at, published_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (spec.id, status, version, db.dumps(data),
             source_yaml or (row["source_yaml"] if row else None), ts, published_at),
        )
        c.execute("INSERT OR IGNORE INTO service_versions (id, version, spec, created_at) VALUES (?,?,?,?)",
                  (spec.id, version, db.dumps(data), ts))
    return SpecUploadResult(id=spec.id, version=version, status=status, result=result)


def get_spec(service_id: str, published_only: bool = False) -> dict:
    with db.connect() as c:
        row = c.execute("SELECT spec, status FROM services WHERE id=?", (service_id,)).fetchone()
    if row is None or (published_only and row["status"] != "published"):
        raise HTTPException(404, f"Unknown service '{service_id}'")
    return json.loads(row["spec"])


def _service_out(row) -> ServiceOut:
    spec = json.loads(row["spec"])
    return ServiceOut(id=row["id"], name=spec["name"], name_hi=spec.get("name_hi", ""),
                      authority=spec.get("authority", ""), status=row["status"], version=row["version"],
                      updated_at=row["updated_at"], published_at=row["published_at"], spec=spec)


def _set_status(service_id: str, status: str) -> ServiceOut:
    with db.connect() as c:
        ts = db.now()
        n = c.execute("UPDATE services SET status=?, updated_at=?, published_at=? WHERE id=?",
                      (status, ts, ts if status == "published" else None, service_id)).rowcount
        if n == 0:
            raise HTTPException(404, f"Unknown service '{service_id}'")
        row = c.execute("SELECT * FROM services WHERE id=?", (service_id,)).fetchone()
    return _service_out(row)


# ---------- routes ----------

_BODY = {"requestBody": {"required": True, "content": {
    "application/yaml": {"schema": {"type": "string"}},
    "application/json": {"schema": {"$ref": "#/components/schemas/RuleSpec"}},
}}}


@router.post("/services/specs/validate", operation_id="validate_service_spec", response_model=ValidationResult,
             summary="[PROPOSED] Validate a rule spec without saving it", openapi_extra=_BODY)
async def validate_service_spec(request: Request) -> ValidationResult:
    spec, errors = validate_text((await request.body()).decode("utf-8"))
    return ValidationResult(valid=spec is not None, id=spec.id if spec else None, errors=errors,
                            spec=spec.model_dump(mode="json") if spec else None)


@router.post("/services/specs", operation_id="upload_service_spec", response_model=SpecUploadResult,
             summary="[PROPOSED] Department uploads or updates a rule spec (YAML or JSON)", openapi_extra=_BODY)
async def upload_service_spec(request: Request, publish: bool | None = Query(
        None, description="true: publish now; false: keep as draft; omitted: keep current status")) -> SpecUploadResult:
    text = (await request.body()).decode("utf-8")
    spec, errors = validate_text(text)
    if spec is None:
        raise HTTPException(422, {"message": "Invalid service spec", "errors": errors})
    return save_spec(spec, source_yaml=text, publish=publish)


@router.get("/services", operation_id="list_services", response_model=list[ServiceOut],
            summary="[PROPOSED] List services (published by default; the MCP server polls this)")
def list_services(status: Literal["published", "draft", "all"] = "published") -> list[ServiceOut]:
    sql, args = "SELECT * FROM services", []
    if status != "all":
        sql, args = sql + " WHERE status=?", [status]
    with db.connect() as c:
        rows = c.execute(sql + " ORDER BY id", args).fetchall()
    return [_service_out(r) for r in rows]


@router.get("/services/{service_id}", operation_id="get_service", response_model=ServiceOut,
            summary="[PROPOSED] Get one service and its current rule spec")
def get_service(service_id: str) -> ServiceOut:
    with db.connect() as c:
        row = c.execute("SELECT * FROM services WHERE id=?", (service_id,)).fetchone()
    if row is None:
        raise HTTPException(404, f"Unknown service '{service_id}'")
    return _service_out(row)


@router.get("/services/{service_id}/yaml", operation_id="get_service_yaml",
            summary="[PROPOSED] The service's rule spec as YAML (original upload if available)")
def get_service_yaml(service_id: str):
    from fastapi.responses import PlainTextResponse
    with db.connect() as c:
        row = c.execute("SELECT spec, source_yaml FROM services WHERE id=?", (service_id,)).fetchone()
    if row is None:
        raise HTTPException(404, f"Unknown service '{service_id}'")
    text = row["source_yaml"] or yaml.safe_dump(json.loads(row["spec"]), allow_unicode=True, sort_keys=False)
    return PlainTextResponse(text, media_type="application/yaml")


@router.get("/services/{service_id}/versions", operation_id="list_service_versions",
            summary="[PROPOSED] Version history of a service spec")
def list_service_versions(service_id: str) -> list[dict]:
    with db.connect() as c:
        rows = c.execute("SELECT id, version, created_at FROM service_versions WHERE id=? ORDER BY version",
                         (service_id,)).fetchall()
    if not rows:
        raise HTTPException(404, f"Unknown service '{service_id}'")
    return [dict(r) for r in rows]


@router.post("/services/{service_id}/publish", operation_id="publish_service", response_model=ServiceOut,
             summary="[PROPOSED] Go live: the MCP server generates tools within seconds")
def publish_service(service_id: str) -> ServiceOut:
    return _set_status(service_id, "published")


@router.post("/services/{service_id}/unpublish", operation_id="unpublish_service", response_model=ServiceOut,
             summary="[PROPOSED] Withdraw: the MCP server removes its tools")
def unpublish_service(service_id: str) -> ServiceOut:
    return _set_status(service_id, "draft")


@router.delete("/services/{service_id}", operation_id="delete_service", status_code=204,
               summary="[PROPOSED] Delete a service spec and its history")
def delete_service(service_id: str) -> None:
    with db.connect() as c:
        if c.execute("DELETE FROM services WHERE id=?", (service_id,)).rowcount == 0:
            raise HTTPException(404, f"Unknown service '{service_id}'")
        c.execute("DELETE FROM service_versions WHERE id=?", (service_id,))
