"""Live transcription: browser microphone -> Sarvam realtime STT -> partial transcripts on screen.

Browser sends binary frames (16 kHz mono PCM16, ~100 ms each) and, when the citizen taps stop, the text
frame {"type": "stop"}. It receives:
    {"type": "ready"}
    {"type": "speech_start"} / {"type": "speech_end"}
    {"type": "partial", "text": "..."}         while speaking, replaces the previous partial
    {"type": "final", "text": "..."}           one utterance is complete (send it to /chat)
    {"type": "done"}                           after stop
    {"type": "error", "error": code, "fallback": "browser"}   then the socket closes

Protocol reference: docs.sarvam.ai "Realtime Streaming Speech-to-Text" (saaras:v4).
The API key never reaches the browser.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
from urllib.parse import urlencode

import websockets
from starlette.websockets import WebSocket, WebSocketDisconnect

from . import config
from .voice import KEYTERMS

log = logging.getLogger("kaagaz.agent")
URL = config.env("SARVAM_REALTIME_URL", "wss://api.sarvam.ai/speech-to-text-realtime/ws")
MAX_SECONDS = 60       # per listening session, so a forgotten tab cannot burn credits
MAX_FRAME = 15_000     # bytes (Sarvam caps a frame at 500 ms = 16,000 bytes)
SILENCE_MS = 1200      # a little longer than the default: elderly speakers pause
LANGS = {"hi": "hi-IN", "en": "en-IN"}


def upstream_url(lang: str) -> str:
    return URL + "?" + urlencode({
        "language_code": LANGS.get(lang, "hi-IN"), "model": "saaras:v4", "mode": "codemix", "stream_type": "fast",
        "sample_rate": 16000, "encoding": "linear16", "silence_duration_ms": SILENCE_MS,
        "keyterms": json.dumps(KEYTERMS, ensure_ascii=False)})


def error_code(e: dict) -> str:
    text = f"{e.get('code', '')} {e.get('message', '')} {e.get('status_code', '')}".lower()
    if "402" in text or "credit" in text or "quota" in text:
        return "credits_exhausted"
    if "key" in text or "401" in text or "403" in text:
        return "no_key"
    if "rate" in text or "429" in text:
        return "rate_limited"
    return "provider_error"


def translate(message: dict) -> dict | None:
    """Sarvam event -> event for the browser (None = nothing to show)."""
    kind, text = message.get("event"), (message.get("text") or "").strip()
    if kind == "transcript.partial":
        return {"type": "partial", "text": text} if text else None
    if kind == "transcript.final":
        return {"type": "final", "text": text}
    if kind in ("vad.speech_start", "vad.speech_end"):
        return {"type": kind.removeprefix("vad.")}
    if kind == "session.begin":
        return {"type": "ready"}
    if kind == "session.end":
        return {"type": "done"}
    if kind == "error" and message.get("is_fatal", True):
        return {"type": "error", "error": error_code(message), "fallback": "browser"}
    return None


async def relay(ws: WebSocket, lang: str) -> None:
    await ws.accept()
    key = os.getenv("SARVAM_API_KEY") or ""

    async def fail(code: str) -> None:
        try:
            await ws.send_json({"type": "error", "error": code, "fallback": "browser"})
            await ws.close()
        except (RuntimeError, WebSocketDisconnect):
            pass

    if not key:
        return await fail("no_key")
    try:
        upstream = await websockets.connect(upstream_url(lang), additional_headers={"api-subscription-key": key},
                                            open_timeout=6, close_timeout=2, max_size=2 ** 20)
    except Exception as e:  # noqa: BLE001 - handshake refused, DNS, timeout: the browser's own STT takes over
        log.warning("realtime STT unavailable: %s: %s", type(e).__name__, str(e)[:160])
        return await fail("network" if isinstance(e, (OSError, TimeoutError)) else error_code({"message": str(e)}))

    async def up() -> None:
        """Microphone -> Sarvam. Returns after stop (or on disconnect)."""
        try:
            while True:
                m = await ws.receive()
                if m["type"] == "websocket.disconnect":
                    await upstream.close()
                    return
                if data := m.get("bytes"):
                    for i in range(0, len(data), MAX_FRAME):
                        chunk = base64.b64encode(data[i:i + MAX_FRAME]).decode()
                        await upstream.send(json.dumps({"event": "audio_input", "audio": chunk}))
                elif "stop" in (m.get("text") or ""):
                    await upstream.send(json.dumps({"event": "end"}))
                    return
        except (websockets.ConnectionClosed, RuntimeError):
            return

    async def down() -> None:
        """Sarvam -> browser, until the session ends."""
        try:
            async for raw in upstream:
                event = translate(json.loads(raw))
                if event:
                    await ws.send_json(event)
                    if event["type"] in ("done", "error"):
                        return
        except (websockets.ConnectionClosed, RuntimeError, WebSocketDisconnect):
            return

    sender, receiver = asyncio.create_task(up()), asyncio.create_task(down())
    try:
        done, _ = await asyncio.wait({sender, receiver}, timeout=MAX_SECONDS, return_when=asyncio.FIRST_COMPLETED)
        if receiver not in done:  # stop was sent (or time is up): allow the last final to arrive
            if not done:
                await upstream.send(json.dumps({"event": "end"}))
            await asyncio.wait({receiver}, timeout=6)
    except websockets.ConnectionClosed:
        pass
    finally:
        for task in (sender, receiver):
            task.cancel()
        await asyncio.gather(sender, receiver, return_exceptions=True)
        await upstream.close()
        try:
            await ws.close()
        except (RuntimeError, WebSocketDisconnect):
            pass
