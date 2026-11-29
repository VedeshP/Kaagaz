"""MOCK of NIC AI (NAPIX) strict-name-match, on its real contract.

Real: `POST https://digateway.napix.gov.in/nic/ai/name-matching/strict-name-match/v1/`,
headers `client-id` / `client-secret`, body `{"name_1", "name_2"}` ->
`{"similarity": 0..1, "message": "..."}`.

Locally the score comes from the Kaagaz rules engine (rapidfuzz + Devanagari<->Latin
transliteration), so swapping in the real NIC service later is a URL + credentials change.
"""

from __future__ import annotations

import os

from fastapi import APIRouter, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from rules.engine import initials_compatible, name_similarity

router = APIRouter(prefix="/nic/ai/name-matching", tags=["MOCK: NIC AI strict-name-match (real contract)"])


class NamePair(BaseModel):
    name_1: str
    name_2: str


def _creds() -> tuple[str, str]:
    return (os.getenv("GOVAPI_CLIENT_ID") or "kaagaz-demo-client",
            os.getenv("GOVAPI_API_KEY") or "kaagaz-demo-key")


@router.post("/strict-name-match/v1/", operation_id="strict_name_match",
             summary="MOCK NIC AI: strict name match (0..1 similarity)")
def strict_name_match(pair: NamePair, client_id: str | None = Header(None, alias="client-id"),
                      client_secret: str | None = Header(None, alias="client-secret")):
    if (client_id, client_secret) != _creds():
        return JSONResponse({"message": "Unauthorized: invalid client-id or client-secret"}, status_code=401)
    score = name_similarity(pair.name_1, pair.name_2) / 100
    if score >= 0.9:
        message = "Names match"
    elif initials_compatible(pair.name_1, pair.name_2):
        message = "Names match except for initials"
    elif score >= 0.75:
        message = "Names partially match"
    else:
        message = "Names do not match"
    return {"similarity": round(score, 4), "message": message}
