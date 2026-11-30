"""Kaagaz dynamic MCP server.

- Generates five tools per published service from its rule spec (govapi `GET /services`
  and/or a specs directory).
- Hot-reloads: polls for new / changed / withdrawn specs, re-registers tools without a
  restart, then sends `notifications/tools/list_changed`.
- Mounts the real-contract e-District certificate pull tools generated from govapi's OpenAPI.
- Generic tools: list_services, resolve_prerequisites, verify_certificate, get_application_status.

Run:  python -m mcp_server                       (streamable HTTP on :8011/mcp)
      python -m mcp_server --transport stdio     (Claude Desktop / MCP Inspector)
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import uuid
from contextlib import asynccontextmanager
from typing import Literal

import httpx2
from fastmcp import FastMCP

from common import access
from common.location import gazetteer
from common.location import resolve_location as lgd_resolve
from common.pincode import validate_pincode as check_pincode
from rules.services import resolve_prerequisites as plan_prerequisites
from vision.compare import compare_documents as vision_compare
from vision.extract import extract_document as vision_extract

from . import config, generator, live
from .watcher import ServiceRegistry, SessionTracker

log = logging.getLogger("kaagaz.mcp")
http = httpx2.AsyncClient(base_url=config.GOVAPI_URL, timeout=15)
sessions = SessionTracker()


@asynccontextmanager
async def lifespan(server: FastMCP):
    asyncio.create_task(asyncio.to_thread(gazetteer))  # load the LGD index (~3 s) in the background
    await registry.refresh()
    task = asyncio.create_task(registry.poll_forever())
    try:
        yield {}
    finally:
        task.cancel()


mcp = FastMCP(
    "kaagaz",
    instructions=(
        "Kaagaz caseworker tools for Uttar Pradesh government services. Only use facts returned by "
        "these tools; never invent rules. Start with list_services, then resolve_prerequisites. For each "
        "service use <id>__questions (one question at a time) and <id>__required_documents to collect "
        "data, <id>__precheck to find problems BEFORE submitting, then <id>__submit. Verify existing "
        "certificates with verify_certificate. The tool list changes when departments publish services."
    ),
    middleware=[sessions, live.CallLogger()],
    lifespan=lifespan,
)
registry = ServiceRegistry(mcp, sessions, http)
live.mount(mcp, registry)


def _service_summary(spec) -> dict:
    return {"id": spec.id, "name_en": spec.name, "name_hi": spec.name_hi, "authority": spec.authority,
            "description": spec.description, "version": spec.version, "prerequisites": spec.prerequisites,
            "issues_certificate": spec.issues_certificate, "sla_days": spec.sla_days,
            "fee_inr": spec.fee_inr, "tools": generator.tool_names(spec.id)}


@mcp.tool
def list_services(lang: Literal["hi", "en"] = "hi") -> dict:
    """List the government services Kaagaz can help with right now, and their tool names.

    If the citizen's need is not in this list, say honestly that Kaagaz cannot help with it yet.
    """
    services = [_service_summary(s) for s in registry.specs.values()]
    return {"lang": lang, "count": len(services), "services": services}


@mcp.tool
def resolve_prerequisites(service_id: str, held_certificates: list[str] | None = None) -> dict:
    """Ordered plan of services to complete for `service_id`: prerequisites first, target last.

    `held_certificates` = service ids whose certificate the citizen already has (verify them with
    verify_certificate and pass them as prerequisite_refs to precheck/submit).
    """
    registry.get(service_id)  # clear error if unknown
    plan = plan_prerequisites(service_id, registry.specs, held_certificates)
    for step in plan["steps"]:
        spec = registry.specs[step["service_id"]]
        step["is_target"] = step["service_id"] == service_id
        if not step["is_target"]:
            step["if_already_have"] = (
                f"verify_certificate(doctype='{spec.issues_certificate}', application_no=..., certificate_id=...)"
                if spec.issues_certificate else "ask for the issued document")
            step["otherwise"] = f"apply first: {step['service_id']}__questions ... {step['service_id']}__submit"
    return plan


@mcp.tool
async def verify_certificate(
    doctype: Literal["incer", "ctcer", "dmcer", "btcer", "dtcer", "dpicr"],
    application_no: str,
    certificate_id: str,
) -> dict:
    """Verify an issued UP e-District certificate via the API Setu pull contract.

    doctype: income=incer, caste=ctcer, domicile=dmcer, birth=btcer, death=dtcer, disability=dpicr.
    Returns the certificate data plus `as_document` (pass as documents.<id>) and
    `as_prerequisite_ref` (pass in prerequisite_refs).
    """
    body = {"txnId": str(uuid.uuid4()), "format": "json",
            "certificateParameters": {"ApplicationNo": application_no, "CertificateID": certificate_id}}
    resp = await http.post(f"/edistrictup/v3/{doctype}/certificate", json=body, headers=config.APISETU_HEADERS)
    data = resp.json()
    if resp.status_code != 200:
        return {"verified": False, "status": resp.status_code, **data}
    cert = data["certificateData"]
    return {
        "verified": True, **data,
        "as_document": cert | {"certificate_number": data["CertificateID"], "issue_date": data["issuedOn"]},
        "as_prerequisite_ref": {"ApplicationNo": data["ApplicationNo"], "CertificateID": data["CertificateID"]},
    }


@mcp.tool
async def get_application_status(application_id: str) -> dict:
    """Status of a submitted application (submitted / under_review / approved / rejected),
    with history and officer remarks (e.g. the rejection reason and what to fix)."""
    resp = await http.get(f"/applications/{application_id}", headers=access.headers())
    if resp.status_code == 404:
        return {"found": False, "application_id": application_id}
    resp.raise_for_status()
    app = resp.json()
    return {"found": True, **{k: app[k] for k in ("id", "service_id", "status", "status_hi", "reason",
                                                  "certificate", "history", "updated_at")}}


@mcp.tool
async def resolve_location(text: str, district: str | None = None, tehsil: str | None = None,
                           pincode: str | None = None) -> dict:
    """Resolve a spoken/typed place in Uttar Pradesh (Hindi, Hinglish or English) to official LGD
    district / tehsil / village codes, e.g. "हरिहरपुर, मोहनलालगंज, लखनऊ".

    Pass any district / tehsil / PIN the citizen already gave to narrow the search. If
    `needs_choice` is true, read the village candidates to the citizen and ask which one.
    If no village matches, the tehsil and district are still usable for the application.
    """
    return await asyncio.to_thread(lgd_resolve, text, district, tehsil, pincode)


@mcp.tool
async def validate_pincode(pincode: str, district: str | None = None) -> dict:
    """Check a 6-digit PIN code: does it exist, which district/state and post offices, and (if
    `district` is given, Hindi or English) whether it belongs to that district.

    Uses the India Post PIN API (cached); works offline from LGD data for UP.
    """
    return await asyncio.to_thread(check_pincode, pincode, district)


@mcp.tool
async def extract_document(image_id: str, doc_type: str, service_id: str | None = None) -> dict:
    """Read an uploaded document photo into structured fields (with per-field confidence).

    doc_type: aadhaar (identity card), ration_card, salary_slip, self_declaration, death_certificate,
    income_certificate, bank_passbook — or any doc id from <service>__required_documents (pass
    service_id so its field list is used). Pass `fields` straight to <service>__precheck as
    documents.<doc_type>. Ask the citizen to confirm anything in `low_confidence`; if
    `doc_type_matches` is false, ask whether they sent the right paper. ID numbers come back masked.
    """
    fields = None
    if service_id and service_id in registry.specs:
        doc = next((d for d in registry.specs[service_id].required_docs if d.id == doc_type), None)
        fields = doc.fields if doc else None
    return await asyncio.to_thread(vision_extract, image_id, doc_type, fields)


@mcp.tool
async def compare_documents(documents: dict[str, dict] | None = None, image_ids: dict[str, str] | None = None,
                            declared: dict | None = None) -> dict:
    """Compare the applicant's name, address, date of birth and income across documents and what
    they said, deterministically (no AI). Each pair gets match / minor_variant / mismatch with a
    Hindi reason.

    documents: {doc_id: fields} (e.g. from extract_document); image_ids: {doc_id: image_id} to use
    stored extractions instead; declared: the citizen's answers (applicant_name, address_line, dob,
    annual_income).
    """
    docs = dict(documents or {})
    for doc_id, image_id in (image_ids or {}).items():
        extraction = await asyncio.to_thread(vision_extract, image_id, doc_id)
        if "error" in extraction:
            return extraction
        docs[doc_id] = extraction["fields"]
    return vision_compare(docs, declared)


def main() -> None:
    parser = argparse.ArgumentParser(description="Kaagaz dynamic MCP server")
    parser.add_argument("--transport", choices=["http", "stdio"], default="http")
    parser.add_argument("--host", default=config.MCP_HOST)
    parser.add_argument("--port", type=int, default=config.MCP_PORT)
    parser.add_argument("--path", default=config.MCP_PATH)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx2").setLevel(logging.WARNING)  # silence per-poll request logs
    if args.transport == "stdio":
        mcp.run("stdio", show_banner=False)
    else:
        mcp.run("http", host=args.host, port=args.port, path=args.path, show_banner=False)


if __name__ == "__main__":
    main()
