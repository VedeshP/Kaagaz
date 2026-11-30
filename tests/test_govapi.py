"""govapi: spec registry, applications, analytics and the three mocks (contract tests)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEADERS = {"X-APISETU-CLIENTID": "kaagaz-demo-client", "X-APISETU-APIKEY": "kaagaz-demo-key"}
TXN = "f7f1469c-29b0-4325-9dfc-c567200a70f7"


def pull_body(app_no="UPINC2026000102", cert_id="INCER5512340988", fmt="pdf", txn=TXN):
    return {"txnId": txn, "format": fmt, "certificateParameters": {"ApplicationNo": app_no, "CertificateID": cert_id}}


# ---------- e-District pull (real API Setu contract) ----------

def test_edistrict_pull_pdf_with_headers(gov_client):
    r = gov_client.post("/edistrictup/v3/incer/certificate", json=pull_body(), headers=HEADERS)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF") and r.headers["x-txn-id"] == TXN


def test_edistrict_live_path_layout(gov_client):
    r = gov_client.post("/certificate/v3/edistrictup/incer", json=pull_body(fmt="json"), headers=HEADERS)
    assert r.status_code == 200 and r.json()["certificateData"]["name"] == "Anil Kumar Yadav"


def test_edistrict_errors_follow_spec(gov_client):
    url = "/edistrictup/v3/incer/certificate"
    assert gov_client.post(url, json=pull_body()).json() == {"error": "invalid_authentication",
                                                             "errorDescription": "Authentication failed"}
    assert gov_client.post(url, json=pull_body()).status_code == 401
    bad_client = HEADERS | {"X-APISETU-CLIENTID": "someone-else"}
    assert gov_client.post(url, json=pull_body(), headers=bad_client).json()["error"] == "invalid_authorization"
    assert gov_client.post(url, json=pull_body(txn="nope"), headers=HEADERS).json()["error"] == "invalid_txnid"
    assert gov_client.post(url, json=pull_body(fmt="doc"), headers=HEADERS).json()["error"] == "invalid_format"
    assert gov_client.post(url, json={"txnId": TXN}, headers=HEADERS).json()["error"] == "missing_parameter"
    nf = gov_client.post(url, json=pull_body(cert_id="NOPE"), headers=HEADERS)
    assert nf.status_code == 404 and nf.json()["error"] == "record_not_found"
    consent = pull_body() | {"consentArtifact": {"consent": {"consentId": "x"}}}
    assert gov_client.post(url, json=consent, headers=HEADERS).json()["error"] == "invalid_consentid"
    assert gov_client.post("/edistrictup/v3/nothing", headers=HEADERS).json()["error"] == "url_not_found"


def test_edistrict_formats_per_doctype_follow_spec(gov_client):
    # The real spec allows xml only for birth certificates (btcer: xml, pdf; others: pdf).
    r = gov_client.post("/edistrictup/v3/btcer/certificate",
                        json=pull_body("UPBRT2024009001", "BTCER3300445566", "xml"), headers=HEADERS)
    assert r.status_code == 200 and "Asha Verma" in r.text and "not a government system" in r.text
    death = pull_body("UPDTH2025004417", "DTCER7700112233", "xml")
    assert gov_client.post("/edistrictup/v3/dtcer/certificate", json=death, headers=HEADERS).json()["error"] \
        == "invalid_format"
    death["format"] = "json"
    assert gov_client.post("/edistrictup/v3/dtcer/certificate", json=death, headers=HEADERS) \
        .json()["certificateData"]["spouse_name"] == "Shanti Devi"


# ---------- NIC AI strict-name-match ----------

def test_strict_name_match_contract(gov_client):
    url = "/nic/ai/name-matching/strict-name-match/v1/"
    creds = {"client-id": "kaagaz-demo-client", "client-secret": "kaagaz-demo-key"}
    assert gov_client.post(url, json={"name_1": "a", "name_2": "b"}).status_code == 401
    same = gov_client.post(url, json={"name_1": "Ramesh Kumar Verma", "name_2": "रमेश कुमार वर्मा"}, headers=creds).json()
    assert set(same) == {"similarity", "message"} and 0.9 <= same["similarity"] <= 1
    initials = gov_client.post(url, json={"name_1": "Ramesh Kumar Verma", "name_2": "Ramesh K. Verma"}, headers=creds)
    assert initials.json()["message"] == "Names match except for initials"
    diff = gov_client.post(url, json={"name_1": "Ramesh Verma", "name_2": "Sunita Devi"}, headers=creds).json()
    assert diff["similarity"] < 0.5 and diff["message"] == "Names do not match"


# ---------- spec registry ----------

def test_seed_publishes_income_and_drafts_widow(gov_client):
    published = {s["id"] for s in gov_client.get("/services").json()}
    assert published == {"income_certificate"}
    everything = {s["id"]: s["status"] for s in gov_client.get("/services", params={"status": "all"}).json()}
    assert everything == {"income_certificate": "published", "widow_pension": "draft"}


def test_publish_unpublish_cycle(gov_client):
    r = gov_client.post("/services/widow_pension/publish")
    assert r.status_code == 200 and r.json()["status"] == "published" and r.json()["published_at"]
    assert "widow_pension" in {s["id"] for s in gov_client.get("/services").json()}
    gov_client.post("/services/widow_pension/unpublish")
    assert "widow_pension" not in {s["id"] for s in gov_client.get("/services").json()}
    assert gov_client.post("/services/nothing/publish").status_code == 404


def test_upload_yaml_versions_and_unchanged(gov_client):
    text = (ROOT / "specs" / "widow_pension.yaml").read_text(encoding="utf-8")
    same = gov_client.post("/services/specs", content=text.encode("utf-8"),
                           headers={"content-type": "application/yaml"}).json()
    assert same["result"] == "unchanged" and same["status"] == "draft"
    changed = text.replace("fee_inr: 0", "fee_inr: 5")
    up = gov_client.post("/services/specs?publish=true", content=changed.encode("utf-8")).json()
    v1 = gov_client.get("/services/widow_pension/versions").json()
    assert up["result"] == "updated" and up["status"] == "published" and up["version"] == 2
    assert [v["version"] for v in v1] == [1, 2]
    assert "fee_inr: 5" in gov_client.get("/services/widow_pension/yaml").text


def test_upload_new_service_json_starts_as_draft(gov_client):
    spec = {"id": "caste_certificate", "name": "Caste Certificate", "name_hi": "जाति प्रमाण पत्र"}
    r = gov_client.post("/services/specs", json=spec).json()
    assert r == {"id": "caste_certificate", "version": 1, "status": "draft", "result": "created"}


def test_invalid_spec_gives_field_level_errors(gov_client):
    bad = "id: Bad-Id\nname: x\nchecks:\n  - {type: name_match, docs: [a.name]}\n"
    r = gov_client.post("/services/specs", content=bad.encode())
    assert r.status_code == 422
    errors = r.json()["detail"]["errors"]
    assert any(e["loc"] == ["id"] for e in errors) and any(e["loc"][:2] == ["checks", "0"] for e in errors)
    v = gov_client.post("/services/specs/validate", content=b"id: [unclosed").json()
    assert v["valid"] is False and v["errors"][0]["type"] == "yaml"
    ok = gov_client.post("/services/specs/validate",
                         content=(ROOT / "specs" / "income_certificate.yaml").read_bytes()).json()
    assert ok["valid"] and ok["id"] == "income_certificate"


# ---------- applications + certificate issue + SARAL status ----------

def _submit(gov_client, **over):
    body = {"service_id": "income_certificate", "applicant_name": "Anil Kumar Yadav",
            "answers": {"annual_income": 72000, "father_or_husband_name": "Ramsewak Yadav"},
            "documents": {"aadhaar": {"address": "Sitapur - 261303", "id_number": "1234 5678 0001"}}} | over
    return gov_client.post("/applications", json=body)


def test_application_flow_issues_pullable_certificate(gov_client):
    r = _submit(gov_client)
    assert r.status_code == 201
    app = r.json()
    assert app["id"].startswith("UP-INC-") and app["status"] == "submitted" and app["status_hi"]
    assert app["payload"]["documents"]["aadhaar"]["id_number"] == "XXXX XXXX 0001"  # masked at rest

    assert gov_client.patch(f"/applications/{app['id']}", json={"status": "rejected"}).status_code == 400
    approved = gov_client.patch(f"/applications/{app['id']}", json={"status": "approved", "officer": "Tehsildar"}).json()
    cert = approved["certificate"]
    assert cert["doctype"] == "incer" and [h["status"] for h in approved["history"]] == ["submitted", "approved"]

    pulled = gov_client.post("/edistrictup/v3/incer/certificate", headers=HEADERS,
                             json=pull_body(cert["ApplicationNo"], cert["CertificateID"], "json")).json()
    assert pulled["certificateData"]["annual_income"] == 72000

    track = gov_client.post("/umang/apisetu/dept/saralapi/ws1/trackStatus", json={"appId": app["id"]}).json()
    assert track["rs"] == "S" and track["pd"]["currentStatus"] == "approved" and len(track["pd"]["trail"]) == 2


def test_rejection_with_reason_and_status(gov_client):
    app = _submit(gov_client).json()
    gov_client.patch(f"/applications/{app['id']}", json={"status": "rejected", "reason": "income proof unsigned"})
    got = gov_client.get(f"/applications/{app['id']}").json()
    assert got["status"] == "rejected" and got["reason"] == "income proof unsigned"


def test_cannot_apply_to_draft_or_unknown_service(gov_client):
    assert _submit(gov_client, service_id="widow_pension").status_code == 404
    assert _submit(gov_client, service_id="passport").status_code == 404


def test_saral_service_list_and_unknown_status(gov_client):
    services = gov_client.post("/umang/apisetu/dept/saralapi/ws1/getServiceList", json={}).json()["pd"]["services"]
    assert [s["serviceId"] for s in services] == ["income_certificate"]
    nf = gov_client.post("/umang/apisetu/dept/saralapi/ws1/trackStatus", json={"appId": "nope"}).json()
    assert nf["rs"] == "F"


# ---------- analytics ----------

def test_analytics_top_failure(gov_client):
    issues = [{"code": "name_mismatch", "reason": "name_match:aadhaar.name~ration_card.head_name", "severity": "warning"},
              {"code": "missing_document", "reason": "missing_document:aadhaar"}]
    for i in range(3):
        assert gov_client.post("/analytics/precheck-events",
                               json={"service_id": "income_certificate", "issues": issues, "session": f"s{i}"}).status_code == 204
    gov_client.post("/analytics/precheck-events", json={"service_id": "income_certificate", "issues": [], "session": "s9"})
    stats = gov_client.get("/analytics/rejections").json()
    assert stats["prechecks_total"] == 4 and stats["precheck_failures_total"] == 3
    top = stats["precheck_failures_by_reason"][0]
    assert top["code"] == "name_mismatch" and top["share_pct"] == 75.0


def test_openapi_includes_real_contract(gov_client):
    schema = gov_client.get("/openapi.json").json()
    assert "/edistrictup/v3/incer/certificate" in schema["paths"]
    assert "RuleSpec" in schema["components"]["schemas"]


def test_console_mount_does_not_shadow_api(gov_client):
    r = gov_client.get("/", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] in ("/docs", "/console/")
    assert gov_client.get("/health").json() == {"ok": True}
    assert gov_client.get("/services").status_code == 200
