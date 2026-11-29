"""Kaagaz agent backend: the citizen app talks to this.

Run from the repo root (after govapi and mcp_server):  uvicorn agent.main:app --port 8012
"""

from __future__ import annotations

import asyncio
import logging
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field

from vision import store as image_store

from . import config
from .core import Agent
from .llm import default_llm
from .mcp_client import MCP
from .session import store as sessions

log = logging.getLogger("kaagaz.agent")
_pending: dict[str, asyncio.Task] = {}  # image_id -> background extraction (warms the cache)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not hasattr(app.state, "agent"):
        app.state.agent = Agent(default_llm(), MCP())
    yield


app = FastAPI(title="Kaagaz agent backend", version="0.1.0", lifespan=lifespan,
              description="Citizen-facing API: chat (text or transcribed voice), document upload, PDF, status.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def agent() -> Agent:
    return app.state.agent


class SessionIn(BaseModel):
    lang: str = Field("hi", pattern="^(hi|en)$")


class UploadRef(BaseModel):
    image_id: str
    doc_type: str


class ChatIn(BaseModel):
    session_id: str
    text: str = ""
    lang: str | None = Field(None, pattern="^(hi|en)$")
    uploads: list[UploadRef] = []


@app.get("/health")
def health() -> dict:
    return {"ok": True, "llm": getattr(agent().llm, "name", "?"), "mcp": agent().mcp.url}


@app.post("/session")
def new_session(body: SessionIn | None = None) -> dict:
    s = sessions.create((body or SessionIn()).lang)
    sessions.save(s)
    return {"session_id": s.id, "session": s.public()}


@app.get("/session/{session_id}")
def get_session(session_id: str) -> dict:
    s = sessions.get(session_id)
    if not s:
        raise HTTPException(404, "unknown session")
    return s.public()


@app.post("/chat")
async def chat(body: ChatIn) -> dict:
    s = sessions.get(body.session_id)
    if not s:
        raise HTTPException(404, "unknown session")
    if body.lang:
        s.lang = body.lang
    if not body.text.strip() and not body.uploads:
        raise HTTPException(400, "text or uploads required")
    for up in body.uploads:  # let a running background extraction finish first
        if (task := _pending.pop(up.image_id, None)) is not None:
            await asyncio.wait([task], timeout=config.TURN_TIMEOUT)
    result = await agent().run_turn(s, body.text.strip(), [u.model_dump() for u in body.uploads])
    sessions.save(s)
    return result


@app.post("/upload")
async def upload(file: UploadFile = File(...), session_id: str | None = Form(None),
                 doc_type: str | None = Form(None)) -> dict:
    data = await file.read()
    try:
        saved = image_store.save_upload(data)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if doc_type:  # start reading now; the next /chat with this upload will hit the cache
        s = sessions.get(session_id) if session_id else None
        args = {"image_id": saved["image_id"], "doc_type": doc_type,
                "service_id": s.service_id if s else None}
        _pending[saved["image_id"]] = asyncio.create_task(agent().mcp.call("extract_document", args))
    return saved | {"doc_type": doc_type, "status": "reading" if doc_type else "stored"}


@app.get("/pdf/{name}")
def get_pdf(name: str) -> FileResponse:
    if not re.fullmatch(r"[A-Za-z0-9_\-]+", name):
        raise HTTPException(400, "bad name")
    path = config.OUTPUT_DIR / f"{name}.pdf"
    if not path.exists():
        raise HTTPException(404, "no such PDF")
    return FileResponse(path, media_type="application/pdf", filename=f"{name}.pdf")


@app.get("/status/{application_id}")
async def status(application_id: str) -> dict:
    return await agent().mcp.call("get_application_status", {"application_id": application_id})


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse("/docs")
