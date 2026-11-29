"""End-to-end smoke test of the dynamic MCP server (Phase 2 done-criteria).

Starts govapi and the MCP server as subprocesses on spare ports with a temporary database,
then, through a real MCP client:
list tools -> precheck mismatch returns a Hindi fix -> submit -> officer approves ->
verify_certificate -> publish widow_pension -> list_changed received (both client modes) ->
5 new tools -> resolve_prerequisites -> unpublish -> tools removed.

Set KAAGAZ_SKIP_SMOKE=1 to skip (e.g. on a machine where the ports are taken).
"""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
POLL = 1.0
APISETU = {"X-APISETU-CLIENTID": "kaagaz-demo-client", "X-APISETU-APIKEY": "kaagaz-demo-key"}

pytestmark = pytest.mark.skipif(os.getenv("KAAGAZ_SKIP_SMOKE") == "1", reason="KAAGAZ_SKIP_SMOKE=1")

# Persona p1 (fictional): a consistent income-certificate case.
ADDRESS = "House No. 42, Village Chandanpur Tola, Tehsil Sidhauli, District Sitapur, Uttar Pradesh - 261303"
ANSWERS = {
    "applicant_name": "Anil Kumar Yadav", "father_or_husband_name": "Ramsewak Yadav",
    "gender": "male", "dob": "1984-03-12", "district": "Sitapur", "tehsil": "Sidhauli", "area_type": "rural",
    "address_line": "House No. 42, Village Chandanpur Tola", "pin": "261303", "income_source": "agriculture",
    "annual_income": 72000, "purpose": "scholarship", "mobile": "9000000001",
}
DOCUMENTS = {
    "aadhaar": {"name": "Anil Kumar Yadav", "name_hi": "अनिल कुमार यादव", "dob": "12/03/1984",
                "address": ADDRESS, "state": "Uttar Pradesh", "pin": "261303"},
    "ration_card": {"head_name": "Anil Kumar Yadav", "members": ["Anil Kumar Yadav", "Kamla Devi"],
                    "address": ADDRESS},
    "self_declaration": {"name": "Anil Kumar Yadav", "annual_income": 72000,
                         "date": (date.today() - timedelta(days=9)).isoformat()},
}
SERVICE_TOOLS = ("questions", "required_documents", "eligibility", "precheck", "submit")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait(url: str, proc: subprocess.Popen, timeout: float = 30) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"{url}: process exited with {proc.returncode}")
        try:
            httpx.get(url, timeout=1)
            return
        except httpx.HTTPError:
            time.sleep(0.3)
    raise TimeoutError(url)


@pytest.fixture(scope="module")
def servers(tmp_path_factory):
    gov_port, mcp_port = _free_port(), _free_port()
    gov_url = f"http://127.0.0.1:{gov_port}"
    env = os.environ | {
        "GOVAPI_DB": str(tmp_path_factory.mktemp("smoke") / "govapi.db"),
        "GOVAPI_URL": gov_url, "MCP_PORT": str(mcp_port), "KAAGAZ_POLL_SECONDS": str(POLL),
        "PYTHONIOENCODING": "utf-8",
    }
    log_dir = tmp_path_factory.mktemp("logs")
    procs = []
    try:
        gov = subprocess.Popen([sys.executable, "-m", "uvicorn", "govapi.main:app", "--port", str(gov_port)],
                               cwd=ROOT, env=env, stdout=open(log_dir / "gov.log", "w"), stderr=subprocess.STDOUT)
        procs.append(gov)
        _wait(f"{gov_url}/health", gov)
        mcp = subprocess.Popen([sys.executable, "-m", "mcp_server"], cwd=ROOT, env=env,
                               stdout=open(log_dir / "mcp.log", "w"), stderr=subprocess.STDOUT)
        procs.append(mcp)
        _wait(f"http://127.0.0.1:{mcp_port}/mcp", mcp)
        yield {"gov": gov_url, "mcp": f"http://127.0.0.1:{mcp_port}/mcp", "logs": log_dir}
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()


def test_dynamic_mcp_end_to_end(servers):
    try:
        asyncio.run(_scenario(servers["gov"], servers["mcp"]))
    except BaseException:
        for name in ("gov.log", "mcp.log"):
            print(f"----- {name} -----\n" + (servers["logs"] / name).read_text(errors="replace")[-3000:])
        raise


async def _scenario(gov_url: str, mcp_url: str) -> None:
    from fastmcp import Client

    def names(tools) -> set[str]:
        return {t.name for t in tools}

    legacy_notes: list[str] = []

    async def legacy_handler(message) -> None:
        if getattr(message, "method", None) == "notifications/tools/list_changed":
            legacy_notes.append(message.method)

    async with httpx.AsyncClient(base_url=gov_url, timeout=15) as http, \
            Client(mcp_url) as client, Client(mcp_url, mode="legacy", message_handler=legacy_handler) as legacy:
        tools = names(await client.list_tools())
        assert {"list_services", "resolve_prerequisites", "verify_certificate", "get_application_status"} <= tools
        assert {f"income_certificate__{a}" for a in SERVICE_TOOLS} <= tools
        assert "edistrictup_incer" in tools, "OpenAPI-generated e-District tools missing"
        assert not any(t.startswith("widow_pension__") for t in tools), "draft service must not have tools"
        await legacy.list_tools()  # registers the legacy session with the server

        loc = (await client.call_tool("resolve_location", {"text": "मोहनलालगंज"})).structured_content
        assert loc["subdistrict"]["name_en"] == "Mohanlalganj" and loc["district"]["name_en"] == "Lucknow"
        assert {"resolve_location", "validate_pincode"} <= tools

        services = (await client.call_tool("list_services", {})).structured_content
        assert [s["id"] for s in services["services"]] == ["income_certificate"]

        q = (await client.call_tool("income_certificate__questions", {"answered_keys": ["applicant_name"]})
             ).structured_content
        assert q["next"][0]["key"] != "applicant_name" and q["next"][0]["ask_hi"]

        # Precheck with a mismatched name -> blocking error with a Hindi fix.
        res = (await client.call_tool("income_certificate__precheck", {
            "answers": ANSWERS | {"applicant_name": "Sunil Singh"}, "documents": DOCUMENTS})).structured_content
        issue = next(i for i in res["issues"] if i["code"] == "name_mismatch")
        assert not res["ok"] and issue["severity"] == "error"
        assert "आधार" in issue["fix_hi"], issue["fix_hi"]

        # Submit is refused while there are errors.
        refused = (await client.call_tool("income_certificate__submit", {
            "applicant_name": "Sunil Singh", "answers": ANSWERS | {"applicant_name": "Sunil Singh"},
            "documents": DOCUMENTS})).structured_content
        assert refused["submitted"] is False

        # Clean precheck, then submit.
        res = (await client.call_tool("income_certificate__precheck",
                                      {"answers": ANSWERS, "documents": DOCUMENTS})).structured_content
        assert res["ok"], res["issues"]
        res = (await client.call_tool("income_certificate__submit", {
            "applicant_name": "Anil Kumar Yadav", "answers": ANSWERS, "documents": DOCUMENTS,
            "mobile": "9000000001"})).structured_content
        app = res["application"]
        assert res["submitted"] and app["status"] == "submitted" and res["next_steps"]["fee_inr"] == 20

        # Officer approves -> certificate issued -> verifiable over the real contract.
        cert = (await http.patch(f"/applications/{app['id']}",
                                 json={"status": "approved", "officer": "smoke"})).json()["certificate"]
        ver = (await client.call_tool("verify_certificate", {
            "doctype": "incer", "application_no": cert["ApplicationNo"],
            "certificate_id": cert["CertificateID"]})).structured_content
        assert ver["verified"] and ver["certificateData"]["name"] == "Anil Kumar Yadav"
        st = (await client.call_tool("get_application_status", {"application_id": app["id"]})).structured_content
        assert st["status"] == "approved" and [h["status"] for h in st["history"]] == ["submitted", "approved"]
        raw = (await client.call_tool("edistrictup_incer", {
            "txnId": "f7f1469c-29b0-4325-9dfc-c567200a70f7", "format": "json",
            "certificateParameters": {"ApplicationNo": "UPINC2026000102", "CertificateID": "INCER5512340988"}}))
        assert "Anil Kumar Yadav" in str(raw.structured_content or raw.content)

        # Hot reload: publish widow_pension while listening for list_changed.
        async with client.listen(tools_list_changed=True) as subscription:
            r = await http.post("/services/widow_pension/publish")
            assert r.status_code == 200, r.text
            await asyncio.wait_for(anext(aiter(subscription)), timeout=POLL * 10)

        tools = names(await client.list_tools())
        assert {f"widow_pension__{a}" for a in SERVICE_TOOLS} <= tools
        await asyncio.sleep(0.5)
        assert legacy_notes, "legacy session got no list_changed notification"

        plan = (await client.call_tool("resolve_prerequisites", {"service_id": "widow_pension"})).structured_content
        assert [s["service_id"] for s in plan["steps"]] == ["income_certificate", "widow_pension"]
        held = (await client.call_tool("resolve_prerequisites", {
            "service_id": "widow_pension", "held_certificates": ["income_certificate"]})).structured_content
        assert [s["service_id"] for s in held["steps"]] == ["widow_pension"]

        res = (await client.call_tool("widow_pension__precheck", {
            "answers": {"applicant_name": "Shanti Devi", "age": 52, "annual_income": 48000, "remarried": False},
            "documents": {"aadhaar": {"name": "Shanti Devi", "state": "Uttar Pradesh"}}})).structured_content
        assert res["issues"][0]["reason"] == "prerequisite_missing:income_certificate"

        # Unpublish -> tools removed.
        async with client.listen(tools_list_changed=True) as subscription:
            await http.post("/services/widow_pension/unpublish")
            await asyncio.wait_for(anext(aiter(subscription)), timeout=POLL * 10)
        assert not any(t.startswith("widow_pension__") for t in names(await client.list_tools()))

        stats = (await http.get("/analytics/rejections")).json()
        assert stats["precheck_failures_total"] >= 2
        assert any(r["code"] == "name_mismatch" for r in stats["precheck_failures_by_reason"])
