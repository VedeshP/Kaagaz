"""MOCK of the Haryana SARAL service APIs (published on API Setu via UMANG), adapted to UP data.

Real server `https://apigw.umangapp.in`, all POST, under `/umang/apisetu/dept/saralapi/ws1/`:
getDeptList, getServiceList, getAboutUs, knowAboutRts, getMasterData, trackStatus.

The **paths** are the real ones. The request/response **field names** below are our
assumption (the public directory page lists the operations but we could not read their
schemas without a subscription), so they are labelled `mock_shape: assumed` in every reply.
The point it demonstrates: a government already publishes "service list" and "track status"
APIs, which is exactly what Kaagaz's proposed platform exposes.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from .. import db
from ..applications import STATUS_HI

router = APIRouter(prefix="/umang/apisetu/dept/saralapi/ws1",
                   tags=["MOCK: SARAL / UMANG service APIs (real paths, assumed fields)"])

DEPARTMENTS = {
    "revenue": {"deptId": "revenue", "deptName": "Revenue Department, Uttar Pradesh", "deptNameHi": "राजस्व विभाग, उत्तर प्रदेश"},
    "women_welfare": {"deptId": "women_welfare", "deptName": "Women Welfare Department, Uttar Pradesh",
                      "deptNameHi": "महिला कल्याण विभाग, उत्तर प्रदेश"},
}


def _envelope(pd: Any, rs: str = "S", rc: str = "00", rd: str = "Success") -> dict:
    # UMANG-style envelope: rs (status S/F), rc (code), rd (description), pd (payload)
    return {"rs": rs, "rc": rc, "rd": rd, "pd": pd, "mock_shape": "assumed"}


class DeptReq(BaseModel):
    deptId: str | None = None
    lang: str = "en"


class TrackReq(BaseModel):
    appId: str
    lang: str = "en"


def _services() -> list[dict]:
    with db.connect() as c:
        rows = c.execute("SELECT spec FROM services WHERE status='published' ORDER BY id").fetchall()
    return [json.loads(r["spec"]) for r in rows]


def _dept_of(spec: dict) -> str:
    return "women_welfare" if "women" in spec.get("department", "").casefold() else "revenue"


@router.post("/getDeptList", operation_id="saral_get_dept_list", summary="MOCK SARAL: department list")
def get_dept_list(_: DeptReq | None = None) -> dict:
    return _envelope({"departments": list(DEPARTMENTS.values())})


@router.post("/getServiceList", operation_id="saral_get_service_list", summary="MOCK SARAL: service list")
def get_service_list(req: DeptReq | None = None) -> dict:
    req = req or DeptReq()
    services = [{"serviceId": s["id"], "serviceName": s["name"], "serviceNameHi": s.get("name_hi", ""),
                 "deptId": _dept_of(s), "rtsDays": s.get("sla_days"), "feeInr": s.get("fee_inr")}
                for s in _services() if not req.deptId or _dept_of(s) == req.deptId]
    return _envelope({"services": services})


@router.post("/knowAboutRts", operation_id="saral_know_about_rts", summary="MOCK SARAL: Right-to-Service timelines")
def know_about_rts(req: DeptReq | None = None) -> dict:
    return _envelope({"rts": [{"serviceId": s["id"], "serviceName": s["name"], "timelineDays": s.get("sla_days"),
                               "designatedOfficer": s.get("authority", ""),
                               "appeal": s.get("appeal")} for s in _services()]})


@router.post("/trackStatus", operation_id="saral_track_status", summary="MOCK SARAL: application status tracking")
def track_status(req: TrackReq) -> dict:
    with db.connect() as c:
        row = c.execute("SELECT * FROM applications WHERE id=?", (req.appId,)).fetchone()
    if row is None:
        return _envelope(None, rs="F", rc="404", rd="Application not found")
    app = db.row_to_dict(row)
    return _envelope({
        "appId": app["id"], "serviceId": app["service_id"], "applicantName": app["applicant_name"],
        "currentStatus": app["status"], "currentStatusHi": STATUS_HI.get(app["status"], ""),
        "remarks": app["reason"], "lastUpdated": app["updated_at"],
        "trail": [{"status": h["status"], "date": h["at"], "remarks": h.get("remark")} for h in app["history"]],
        "certificate": app["certificate"],
    })
