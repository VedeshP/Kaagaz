"""[PROPOSED] Analytics: where citizens get stuck. Agents report anonymised precheck outcomes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from rules.engine import COLLECTION_CODES

from . import db

router = APIRouter(tags=["PROPOSED: analytics"])


class PrecheckEvent(BaseModel):
    service_id: str
    issues: list[dict[str, Any]]
    session: str | None = None  # opaque id, used only to count distinct prechecks


class RejectionStats(BaseModel):
    prechecks_total: int
    precheck_failures_total: int
    precheck_failures_by_code: list[dict[str, Any]]
    precheck_failures_by_reason: list[dict[str, Any]]
    officer_rejections_total: int
    officer_rejections_by_reason: list[dict[str, Any]]
    applications_by_status: dict[str, int]


@router.post("/analytics/precheck-events", operation_id="report_precheck_events", status_code=204,
             summary="[PROPOSED] Caseworker agents report precheck outcomes (codes and reasons only, no PII)")
def report_precheck_events(event: PrecheckEvent) -> None:
    ts = db.now()
    # Only real problems count; "not collected yet" codes would drown the signal.
    rows = [(event.service_id, i.get("code", "unknown"), i.get("reason", i.get("code", "unknown")),
             i.get("severity", "error"), event.session, ts)
            for i in event.issues if i.get("code") not in COLLECTION_CODES]
    if not rows:  # a clean precheck is still a precheck
        rows = [(event.service_id, "ok", "ok", "ok", event.session, ts)]
    with db.connect() as c:
        c.executemany("INSERT INTO precheck_events (service_id, code, reason, severity, session, created_at)"
                      " VALUES (?,?,?,?,?,?)", rows)


@router.get("/analytics/rejections", operation_id="rejection_analytics", response_model=RejectionStats,
            summary="[PROPOSED] Top precheck failures and officer rejections, per service")
def rejection_analytics(service_id: str | None = None) -> RejectionStats:
    where, args = ("WHERE service_id=?", [service_id]) if service_id else ("", [])
    fail = f"{where} {'AND' if where else 'WHERE'} code!='ok'"
    with db.connect() as c:
        def q(sql: str, a=args) -> list[dict]:
            return [dict(r) for r in c.execute(sql, a).fetchall()]
        # A precheck = one report (session+timestamp); events without a session count per timestamp.
        total = c.execute(f"SELECT COUNT(DISTINCT COALESCE(session,'') || created_at || service_id)"
                          f" FROM precheck_events {where}", args).fetchone()[0]
        by_code = q(f"SELECT code, COUNT(*) AS count FROM precheck_events {fail} GROUP BY code ORDER BY count DESC")
        by_reason = q(f"SELECT service_id, code, reason, COUNT(*) AS count FROM precheck_events {fail}"
                      f" GROUP BY service_id, reason ORDER BY count DESC")
        rejections = q(f"SELECT service_id, reason, COUNT(*) AS count FROM applications {where}"
                       f" {'AND' if where else 'WHERE'} status='rejected' GROUP BY service_id, reason ORDER BY count DESC")
        statuses = {r["status"]: r["count"] for r in
                    q(f"SELECT status, COUNT(*) AS count FROM applications {where} GROUP BY status")}
    failures = sum(r["count"] for r in by_code)
    for r in by_reason:
        r["share_pct"] = round(100 * r["count"] / total, 1) if total else 0.0
    return RejectionStats(
        prechecks_total=total, precheck_failures_total=failures,
        precheck_failures_by_code=by_code, precheck_failures_by_reason=by_reason,
        officer_rejections_total=sum(r["count"] for r in rejections),
        officer_rejections_by_reason=rejections, applications_by_status=statuses,
    )
