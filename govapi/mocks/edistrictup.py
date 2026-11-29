"""MOCK of the API Setu "eDistrict Uttar Pradesh" certificate pull API (v3), on its real contract.

Routes, operationIds, request bodies, auth headers and error codes come from the real OpenAPI
spec (`openapi/edistrictup.yaml`, via APIs.guru). Two path styles are served:

- `/edistrictup/v3/<doctype>/certificate`  : paths as in the published OpenAPI file
- `/certificate/v3/edistrictup/<doctype>`  : the live API Setu server layout (29 Nov 2026)

Swapping to production = base URL + real `X-APISETU-CLIENTID` / `X-APISETU-APIKEY`.
The only deliberate extension is `format: "json"` (labelled), so agents can read a
certificate without parsing a PDF.
"""

from __future__ import annotations

import copy
import json
import os
import uuid
from pathlib import Path
from xml.sax.saxutils import quoteattr

import yaml
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from .. import db
from ..pdf import TITLES, render_certificate

SPEC_PATH = Path(__file__).parent / "openapi" / "edistrictup.yaml"
SPEC = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))
TAG = "MOCK: API Setu e-District UP pull API (real contract)"


def client_id() -> str:
    return os.getenv("GOVAPI_CLIENT_ID") or "kaagaz-demo-client"


def api_key() -> str:
    return os.getenv("GOVAPI_API_KEY") or "kaagaz-demo-key"


# (error, errorDescription) pairs exactly as enumerated in the real spec.
ERRORS = {
    "missing_parameter": (400, "Please provide all mandatory parameters"),
    "invalid_parameter": (400, "Bad request"),
    "invalid_format": (400, "The format parameter is invalid"),
    "invalid_txnid": (400, "The txnId parameter must be in UUID format"),
    "invalid_consentid": (400, "The consentId parameter must be in UUID format"),
    "invalid_authentication": (401, "Authentication failed"),
    "invalid_authorization": (401, "You are not authorized to use this API"),
    "record_not_found": (404, "No record found"),
    "url_not_found": (404, "Your API url or path is incorrect"),
}

spec_router = APIRouter(prefix="/edistrictup/v3", tags=[TAG])
live_router = APIRouter(prefix="/certificate/v3/edistrictup", tags=[TAG])


def error(code: str) -> JSONResponse:
    status, description = ERRORS[code]
    return JSONResponse({"error": code, "errorDescription": description}, status_code=status)


def _is_uuid(value) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except ValueError:
        return False


def _validate(request: Request, body, formats: list[str]) -> str | None:
    """Return an error code, or None if the request is valid (checks in API Setu order)."""
    key, client = request.headers.get("X-APISETU-APIKEY"), request.headers.get("X-APISETU-CLIENTID")
    if not key or not client or key != api_key():
        return "invalid_authentication"
    if client != client_id():
        return "invalid_authorization"
    if not isinstance(body, dict):
        return "invalid_parameter"
    params = body.get("certificateParameters")
    if not body.get("txnId") or not body.get("format") or not isinstance(params, dict) \
            or not params.get("ApplicationNo") or not params.get("CertificateID"):
        return "missing_parameter"
    if not _is_uuid(body["txnId"]):
        return "invalid_txnid"
    if body["format"] not in formats:
        return "invalid_format"
    consent = body.get("consentArtifact")
    if consent is not None:
        if not isinstance(consent, dict) or not isinstance(consent.get("consent"), dict):
            return "invalid_parameter"
        if not _is_uuid(consent["consent"].get("consentId", "")):
            return "invalid_consentid"
    return None


def _render_xml(doctype: str, cert: dict) -> str:
    attrs = " ".join(f"{k}={quoteattr(str(v))}" for k, v in cert["data"].items())
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<Certificate language="99" name={quoteattr(TITLES[doctype])} type={quoteattr(doctype.upper())} '
            f'number={quoteattr(cert["certificate_id"])} issueDate={quoteattr(cert["issued_on"])} status="A">'
            f'<IssuedBy><Organization name="Kaagaz mock e-District (not a government system)"/></IssuedBy>'
            f'<CertificateData {attrs}/></Certificate>')


def lookup(doctype: str, application_no: str, certificate_id: str) -> dict | None:
    with db.connect() as c:
        row = c.execute(
            "SELECT * FROM certificates WHERE doctype=? AND application_no=? AND certificate_id=?",
            (doctype, application_no, certificate_id),
        ).fetchone()
    return db.row_to_dict(row)


def _make_handler(doctype: str, formats: list[str]):
    async def pull_certificate(request: Request) -> Response:
        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            body = None
        if code := _validate(request, body, formats):
            return error(code)

        params = body["certificateParameters"]
        cert = lookup(doctype, params["ApplicationNo"], params["CertificateID"])
        if cert is None:
            return error("record_not_found")

        headers = {"X-Txn-Id": body["txnId"]}
        if body["format"] == "json":
            return JSONResponse({
                "txnId": body["txnId"], "doctype": doctype, "title": TITLES[doctype],
                "ApplicationNo": cert["application_no"], "CertificateID": cert["certificate_id"],
                "issuedOn": cert["issued_on"], "status": "valid", "certificateData": cert["data"],
            }, headers=headers)
        if body["format"] == "xml":
            return Response(_render_xml(doctype, cert), media_type="application/xml", headers=headers)
        headers["Content-Disposition"] = f'inline; filename="{doctype}_{cert["certificate_id"]}.pdf"'
        return Response(render_certificate(doctype, cert), media_type="application/pdf", headers=headers)

    pull_certificate.__name__ = f"pull_{doctype}"
    return pull_certificate


def _openapi_extra(op: dict) -> tuple[dict, list[str]]:
    """Reuse the real operation's requestBody/responses/security, adding the json extension."""
    request_body = copy.deepcopy(op["requestBody"])
    fmt = request_body["content"]["application/json"]["schema"]["properties"]["format"]
    real_formats = list(fmt["enum"])
    fmt["enum"] = [*real_formats, "json"]
    fmt["description"] += " ('json' is a Kaagaz mock extension, not part of API Setu.)"
    responses = copy.deepcopy(op["responses"])
    responses["200"]["content"]["application/json"] = {
        "example": {"txnId": "...", "certificateData": {"name": "..."}},
    }
    return {"requestBody": request_body, "responses": responses, "security": op["security"]}, \
        [*real_formats, "json"]


DOCTYPES: list[str] = []
for _path, _item in SPEC["paths"].items():
    _op = _item["post"]
    _doctype = _op["operationId"]
    DOCTYPES.append(_doctype)
    _extra, _formats = _openapi_extra(_op)
    # Spec-file layout: these are the operations FastMCP turns into tools (Phase 2).
    spec_router.add_api_route(
        _path, _make_handler(_doctype, _formats), methods=["POST"], operation_id=_doctype,
        summary=_op["summary"], description=_op["description"], response_class=Response, openapi_extra=_extra)
    # Live layout: same handler, hidden from the schema to avoid duplicate operationIds.
    live_router.add_api_route(f"/{_doctype}", _make_handler(_doctype, _formats), methods=["POST"],
                              include_in_schema=False)
# Solvency (/slcer) is on the live server but not in the published spec file.
live_router.add_api_route("/slcer", _make_handler("slcer", ["pdf", "xml", "json"]), methods=["POST"],
                          include_in_schema=False)


@spec_router.api_route("/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
@live_router.api_route("/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
async def unknown_path(rest: str) -> JSONResponse:
    return error("url_not_found")


def openapi_components() -> dict:
    """Components (schemas, responses, security schemes) that the reused operations $ref."""
    return copy.deepcopy(SPEC["components"])
