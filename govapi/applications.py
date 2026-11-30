"""[PROPOSED] Applications: accept pre-checked packets, officer decisions, status history.

On approval of a service that `issues_certificate`, a certificate is created that is then
pullable through the mock e-District API (real API Setu contract).
"""

from __future__ import annotations

import json
import secrets
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from common.masking import mask
from common.text import fold_name

from . import db
from .registry import get_spec

router = APIRouter(tags=["PROPOSED: applications"])

STATUSES = ("submitted", "under_review", "approved", "rejected")
STATUS_HI = {"submitted": "जमा हो गया", "under_review": "जाँच चल रही है",
             "approved": "स्वीकृत", "rejected": "अस्वीकृत"}


class ApplicationIn(BaseModel):
    service_id: str
    applicant_name: str
    mobile: str | None = None
    answers: dict[str, Any] = {}
    documents: dict[str, dict[str, Any]] = {}
    prerequisite_refs: dict[str, dict[str, Any]] = {}
    precheck: dict[str, Any] | None = None
    channel: str = "voice-agent"
    language: str = "hi"


class ApplicationOut(BaseModel):
    id: str
    service_id: str
    applicant_name: str
    status: str
    status_hi: str = ""
    reason: str | None = None
    officer: str | None = None
    certificate: dict[str, Any] | None = None
    history: list[dict[str, Any]] = []
    created_at: str
    updated_at: str
    payload: dict[str, Any]
    precheck: dict[str, Any] | None = None


class ApplicationDecision(BaseModel):
    status: Literal["under_review", "approved", "rejected"]
    reason: str | None = None
    officer: str | None = None


def _out(row) -> ApplicationOut:
    d = db.row_to_dict(row)
    return ApplicationOut(**d, status_hi=STATUS_HI.get(d["status"], ""))


@lru_cache(maxsize=1)
def _sample_people() -> set[str]:
    path = Path(__file__).resolve().parent.parent / "data" / "personas.json"
    people = json.loads(path.read_text(encoding="utf-8"))["personas"]
    return {fold_name(p[k]) for p in people for k in ("name_hi", "name_en")}


def visible(request: Request, app: ApplicationOut) -> bool:
    """The public demo user sees only the fictional sample people, never what other visitors entered."""
    return getattr(request.state, "role", "officer") != "demo" or fold_name(app.applicant_name) in _sample_people()


def load(application_id: str) -> ApplicationOut:
    with db.connect() as c:
        row = c.execute("SELECT * FROM applications WHERE id=?", (application_id,)).fetchone()
    if row is None:
        raise HTTPException(404, f"Unknown application '{application_id}'")
    return _out(row)


@router.post("/applications", operation_id="submit_application", response_model=ApplicationOut,
             status_code=201, summary="[PROPOSED] Submit a pre-checked application packet")
def submit_application(app: ApplicationIn) -> ApplicationOut:
    get_spec(app.service_id, published_only=True)  # 404 if unknown or not live
    payload = app.model_dump(exclude={"precheck"})
    payload["documents"] = mask(payload["documents"])  # never store full ID / account numbers
    with db.connect() as c:
        n = c.execute("SELECT COUNT(*) FROM applications WHERE service_id=?", (app.service_id,)).fetchone()[0] + 1
        app_id = f"UP-{app.service_id[:3].upper()}-{date.today().year}-{n:06d}"
        while c.execute("SELECT 1 FROM applications WHERE id=?", (app_id,)).fetchone():
            n += 1
            app_id = f"UP-{app.service_id[:3].upper()}-{date.today().year}-{n:06d}"
        ts = db.now()
        history = [{"status": "submitted", "at": ts, "by": app.channel, "remark": None}]
        c.execute(
            "INSERT INTO applications (id, service_id, applicant_name, payload, precheck, status,"
            " history, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (app_id, app.service_id, app.applicant_name, db.dumps(payload),
             db.dumps(app.precheck) if app.precheck else None, "submitted", db.dumps(history), ts, ts),
        )
    return load(app_id)


@router.get("/applications", operation_id="list_applications", response_model=list[ApplicationOut],
            summary="[PROPOSED] List applications (officer inbox)")
def list_applications(request: Request, status: str | None = None, service_id: str | None = None) -> list[ApplicationOut]:
    sql, args = "SELECT * FROM applications WHERE 1=1", []
    if status:
        sql, args = sql + " AND status=?", [*args, status]
    if service_id:
        sql, args = sql + " AND service_id=?", [*args, service_id]
    with db.connect() as c:
        rows = c.execute(sql + " ORDER BY created_at DESC, id DESC", args).fetchall()
    return [a for a in map(_out, rows) if visible(request, a)]


@router.get("/applications/{application_id}", operation_id="get_application",
            response_model=ApplicationOut, summary="[PROPOSED] Application status and history")
def get_application(request: Request, application_id: str) -> ApplicationOut:
    app = load(application_id)
    if not visible(request, app):
        raise HTTPException(403, "The demo user can only see the sample people's applications.")
    return app


def _issue_certificate(c, app: dict, doctype: str, authority: str) -> dict:
    answers = app["payload"].get("answers", {})
    aadhaar = app["payload"].get("documents", {}).get("aadhaar", {})
    issued = date.today()
    data = {
        "name": app["applicant_name"],
        "father_or_husband_name": answers.get("father_or_husband_name", ""),
        "address": aadhaar.get("address", ""),
        **({"annual_income": answers["annual_income"]} if "annual_income" in answers else {}),
        "valid_till": (issued + timedelta(days=365 * 3)).isoformat(),
        "issuing_authority": authority,
    }
    cert_id = f"{doctype.upper()}{secrets.randbelow(10**10):010d}"
    c.execute("INSERT INTO certificates VALUES (?,?,?,?,?,?)",
              (doctype, app["id"], cert_id, app["applicant_name"], db.dumps(data), issued.isoformat()))
    return {"doctype": doctype, "ApplicationNo": app["id"], "CertificateID": cert_id}


@router.patch("/applications/{application_id}", operation_id="decide_application",
              response_model=ApplicationOut, summary="[PROPOSED] Officer marks under review, approves or rejects")
def decide_application(request: Request, application_id: str, decision: ApplicationDecision) -> ApplicationOut:
    if decision.status == "rejected" and not decision.reason:
        raise HTTPException(400, "A reason is required to reject an application")
    app = get_application(request, application_id).model_dump()
    spec = get_spec(app["service_id"])
    with db.connect() as c:
        certificate = app["certificate"]
        doctype = spec.get("issues_certificate")
        if decision.status == "approved" and doctype and not certificate:
            certificate = _issue_certificate(c, app, doctype, spec.get("authority", ""))
        ts = db.now()
        history = app["history"] + [{"status": decision.status, "at": ts, "by": decision.officer or "officer",
                                     "remark": decision.reason}]
        c.execute("UPDATE applications SET status=?, reason=?, officer=?, certificate=?, history=?, updated_at=?"
                  " WHERE id=?",
                  (decision.status, decision.reason, decision.officer,
                   db.dumps(certificate) if certificate else None, db.dumps(history), ts, application_id))
    return load(application_id)
