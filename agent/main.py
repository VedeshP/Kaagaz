"""Kaagaz agent backend: the citizen app talks to this.

Run from the repo root (after govapi and mcp_server):  uvicorn agent.main:app --port 8012
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from vision import store as image_store

from . import config, limits, voice
from . import live_stt
from .core import GREETING, NOT_HEARD, Agent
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
app.add_middleware(limits.RateLimit)
app.add_middleware(GZipMiddleware, minimum_size=1024)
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
    return {"ok": True, "llm": getattr(agent().llm, "name", "?"), "mcp": agent().mcp.url, "voice": voice.available()}


# ---------- voice ----------

def _voice_error(e: voice.VoiceError) -> JSONResponse:
    """Client-side problems -> 400 (record again); provider problems -> 503 (use the browser's speech)."""
    retry = e.code in ("bad_audio", "too_long")
    return JSONResponse({"error": e.code, "message": e.message, "fallback": "retry" if retry else "browser"},
                        status_code=400 if retry else 503)


def _with_audio(result: dict, lang: str) -> dict:
    key = voice.register(result["reply"], lang)
    return result | {"audio_url": f"/tts/{key}.mp3", "audio_cached": voice.cached_audio(key) is not None}


@app.post("/stt")
async def stt(audio: UploadFile = File(...), lang: str = Form("hi")):
    """Push-to-talk clip (WebM/Opus, MP4, OGG, WAV; < 30 s) -> text. 503 + fallback=browser if Sarvam fails."""
    try:
        return await voice.transcribe(await audio.read(), lang)
    except voice.VoiceError as e:
        return _voice_error(e)


@app.websocket("/ws/stt")
async def ws_stt(ws: WebSocket, lang: str = "hi"):
    """Live transcription: 16 kHz mono PCM16 frames in, partial/final transcripts out (see live_stt)."""
    await live_stt.relay(ws, lang if lang in ("hi", "en") else "hi")


class TTSIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=voice.MAX_TTS_CHARS)
    lang: str = Field("hi", pattern="^(hi|en)$")


async def _speak(text: str, lang: str):
    key = voice.tts_key(text, lang)
    if path := voice.cached_audio(key):
        return FileResponse(path, media_type="audio/mpeg", headers={"X-Kaagaz-Audio": "cached"})
    try:
        chunks = await voice.open_stream(text, lang)
    except voice.VoiceError as e:
        return _voice_error(e)
    return StreamingResponse(chunks, media_type="audio/mpeg", headers={"X-Kaagaz-Audio": "sarvam"})


@app.post("/tts")
async def tts(body: TTSIn):
    """Text -> MP3 (cached, else streamed from Sarvam). 503 + fallback=browser if Sarvam fails."""
    return await _speak(body.text, body.lang)


@app.get("/tts/{key}.mp3")
async def tts_by_key(key: str):
    """Audio for a reply (`audio_url` in /chat and /voice responses), usable directly as <audio src>."""
    if not re.fullmatch(r"[0-9a-f]{32}", key):
        raise HTTPException(400, "bad key")
    if path := voice.cached_audio(key):
        return FileResponse(path, media_type="audio/mpeg", headers={"X-Kaagaz-Audio": "cached"})
    if not (entry := voice.registered(key)):
        raise HTTPException(404, "unknown audio")
    return await _speak(*entry)


@app.post("/voice")
async def voice_turn(audio: UploadFile = File(...), session_id: str = Form(...), lang: str | None = Form(None)):
    """One voice turn: recording -> text -> Kaagaz reply (+ audio_url). If speech-to-text fails, answers
    503 + fallback=browser: use the browser's SpeechRecognition and send the text to /chat instead."""
    s = sessions.get(session_id)
    if not s:
        raise HTTPException(404, "unknown session")
    try:
        heard = await voice.transcribe(await audio.read(), lang or s.lang)
    except voice.VoiceError as e:
        return _voice_error(e)
    if not heard["text"]:
        reply = NOT_HEARD[s.lang]
        return JSONResponse({"error": "no_speech", "message": reply, "fallback": "retry",
                             "audio_url": f"/tts/{voice.register(reply, s.lang)}.mp3"}, status_code=400)
    result = await chat(ChatIn(session_id=session_id, text=heard["text"], lang=lang))
    return result | {"transcript": heard}


@app.post("/session")
def new_session(body: SessionIn | None = None) -> dict:
    s = sessions.create((body or SessionIn()).lang)
    sessions.save(s)
    greeting = GREETING[s.lang]
    key = voice.register(greeting, s.lang)
    return {"session_id": s.id, "session": s.public(), "greeting": greeting, "greeting_audio_url": f"/tts/{key}.mp3"}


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
    return _with_audio(result, s.lang)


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


DOCS = config.ROOT / "data" / "documents"


@app.get("/specimens")
def specimens() -> list[dict]:
    """Fictional SPECIMEN papers, so anyone can try the app without using a real document."""
    people = json.loads((config.ROOT / "data" / "personas.json").read_text(encoding="utf-8"))["personas"]
    images = json.loads((DOCS / "index.json").read_text(encoding="utf-8"))["images"]
    return [{"id": p["id"], "name_hi": p["name_hi"], "name_en": p["name_en"], "scenario": p["scenario"],
             "documents": [{"url": f"/specimens/{i['path']}", "doc_type": i["spec_doc_id"],
                            "phone_photo": "phone" in i["path"]} for i in images if i["persona_id"] == p["id"]]}
            for p in people]


@app.get("/specimens/{persona}/{name}.png")
def specimen(persona: str, name: str) -> FileResponse:
    path = DOCS / persona / f"{name}.png"
    if not re.fullmatch(r"\w+", persona) or not re.fullmatch(r"\w+", name) or not path.exists():
        raise HTTPException(404, "no such specimen")
    return FileResponse(path, media_type="image/png")


_live: dict = {"at": 0.0, "body": None}


@app.get("/live-services")
async def live_services() -> dict:
    """Services (and their tools) the MCP server offers right now; the site and app show new ones as they appear."""
    if time.monotonic() - _live["at"] > 1.5 or _live["body"] is None:
        try:
            tools = await agent().mcp.list_tools()
            async with httpx.AsyncClient(base_url=config.GOVAPI_URL, timeout=10) as http:
                published = (await http.get("/services")).json()  # not an MCP call: would flood the live log
        except Exception as e:  # noqa: BLE001 - MCP server restarting
            raise HTTPException(503, "MCP server not reachable") from e
        names = {t["name"] for t in tools}
        _live.update(at=time.monotonic(), body={"tool_count": len(tools), "services": [
            {"id": s["id"], "name_en": s["name"], "name_hi": s["name_hi"], "version": s["version"]} for s in published
            if f"{s['id']}__questions" in names]})
    return _live["body"]


@app.get("/app-config")
def app_config() -> dict:
    """Where the Studio lives (compose: govapi's port; single container: same origin)."""
    return {"studio_url": config.env("KAAGAZ_STUDIO_URL", ""), "voice": voice.available()["sarvam_key"]}


WEB = config.ROOT / "web"


@app.get("/", include_in_schema=False)
def root():
    """The citizen web app (web/index.html) once it exists; the API docs until then."""
    index = WEB / "index.html"
    return FileResponse(index) if index.exists() else RedirectResponse("/docs")


# Static assets of the citizen app (web/), served from the same origin as the API so the browser
# allows the microphone on localhost without CORS or https setup. Mounted last: API routes win.
app.mount("/", StaticFiles(directory=WEB, html=True, check_dir=False), name="web")
