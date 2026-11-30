"""Voice: Sarvam speech-to-text (saaras:v4) and text-to-speech (bulbul:v4-flash), with caching.

STT: browser audio (WebM/Opus, MP4, OGG, WAV...) -> ffmpeg -> 16 kHz mono WAV -> Sarvam REST
     (`mode=codemix`: Hindi in Devanagari, English words in Latin), domain keyterms included.
TTS: text -> cached MP3 if we have it, else Sarvam HTTP streaming (MP3) while caching the bytes.

Every failure is a VoiceError with a stable `code`; the API turns it into HTTP 503 with
`"fallback": "browser"`, the signal for the web app to use the browser's own SpeechRecognition /
speechSynthesis (and, after that, typing - Wispr Flow dictation works in the text box).

Caches (by sha256 of voice + text):
- data/audio/        committed: fixed demo prompts made by scripts/precache_demo.py (offline at the finale)
- data/cache/tts/    runtime (Docker volume)
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx

from . import config

SARVAM = "https://api.sarvam.ai"
STT_MODEL = config.env("SARVAM_STT_MODEL", "saaras:v4")
TTS_MODEL = config.env("SARVAM_TTS_MODEL", "bulbul:v4-flash")
VOICES = {  # a speaker must belong to TTS_MODEL or Sarvam answers 400
    "hi": config.env("SARVAM_TTS_VOICE", "aparna_hi_kyc"),
    "en": config.env("SARVAM_TTS_VOICE_EN", "simran_enhi_customer"),
}
TTS_LANG = {"hi": "hi-IN", "en": "en-IN"}
DEMO_AUDIO = config.ROOT / "data" / "audio"
RUNTIME_AUDIO = config.ROOT / "data" / "cache" / "tts"
MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_TTS_CHARS = 2400
CLIP_LIMIT_SECONDS = 29  # Sarvam REST is for clips under 30 s

# Words the recogniser should expect (saaras:v4 keyterms, max 50).
KEYTERMS = [
    "आय प्रमाण पत्र", "विधवा पेंशन", "निराश्रित महिला पेंशन", "तहसील", "तहसीलदार", "लेखपाल", "राशन कार्ड",
    "आधार कार्ड", "पहचान पत्र", "स्व-घोषणा पत्र", "वेतन पर्ची", "शपथ पत्र", "मृत्यु प्रमाण पत्र", "बैंक पासबुक",
    "स्कॉलरशिप", "छात्रवृत्ति", "जन सेवा केंद्र", "पिन कोड", "मोहल्ला", "ग्राम", "ज़िला",
    "income certificate", "Aadhaar", "e-District", "scholarship", "pension",
    "लखनऊ", "बाराबंकी", "सीतापुर", "वाराणसी", "ग़ाज़ीपुर", "मोहनलालगंज", "नवाबगंज", "सिधौली", "प्रयागराज",
]


class VoiceError(Exception):
    """code: no_key | credits_exhausted | rate_limited | bad_audio | too_long | provider_error | network"""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code, self.message = code, message or code


def _key() -> str:
    key = os.getenv("SARVAM_API_KEY") or ""
    if not key:
        raise VoiceError("no_key", "SARVAM_API_KEY is not set")
    return key


def _raise_for(resp: httpx.Response, what: str) -> None:
    if resp.status_code < 400:
        return
    code = {401: "no_key", 403: "no_key", 402: "credits_exhausted", 429: "rate_limited"}.get(resp.status_code,
                                                                                            "provider_error")
    raise VoiceError(code, f"Sarvam {what} {resp.status_code}: {resp.text[:200]}")


def available() -> dict:
    return {"sarvam_key": bool(os.getenv("SARVAM_API_KEY")), "stt_model": STT_MODEL, "tts_model": TTS_MODEL,
            "voices": VOICES}


# ---------- speech-to-text ----------

def to_wav16k(data: bytes) -> tuple[bytes, float]:
    """Any browser audio -> 16 kHz mono PCM16 WAV (and its duration in seconds)."""
    try:
        out = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-ac", "1", "-ar", "16000",
             "-sample_fmt", "s16", "-f", "wav", "pipe:1"],
            input=data, capture_output=True, check=True, timeout=30).stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError) as e:
        raise VoiceError("bad_audio", f"could not decode the recording: {type(e).__name__}") from e
    seconds = max(len(out) - 44, 0) / (16000 * 2)  # PCM16 mono after the 44-byte header
    if seconds < 0.2:
        raise VoiceError("bad_audio", "the recording is empty")
    return out, seconds


async def transcribe(data: bytes, lang: str = "hi", mode: str = "codemix",
                     http: httpx.AsyncClient | None = None) -> dict:
    """Recorded clip -> {"text", "language_code", "seconds", "provider"}."""
    if not data:
        raise VoiceError("bad_audio", "no audio received")
    if len(data) > MAX_AUDIO_BYTES:
        raise VoiceError("too_long", "recording too large")
    key = _key()
    wav, seconds = await asyncio.to_thread(to_wav16k, data)
    if seconds > CLIP_LIMIT_SECONDS:
        raise VoiceError("too_long", f"recording is {seconds:.0f} s; keep it under {CLIP_LIMIT_SECONDS} s")
    form = {"model": STT_MODEL, "mode": mode, "language_code": "hi-IN" if lang == "hi" else "unknown",
            "keyterms": json.dumps(KEYTERMS, ensure_ascii=False)}
    started = time.time()
    try:
        async with _client(http) as client:
            resp = await client.post(f"{SARVAM}/speech-to-text", headers={"api-subscription-key": key},
                                     files={"file": ("clip.wav", wav, "audio/wav")}, data=form)
    except httpx.HTTPError as e:
        raise VoiceError("network", f"Sarvam unreachable: {type(e).__name__}") from e
    _raise_for(resp, "STT")
    body = resp.json()
    return {"text": (body.get("transcript") or "").strip(), "language_code": body.get("language_code"),
            "audio_seconds": round(seconds, 1), "seconds": round(time.time() - started, 2),
            "provider": f"sarvam:{STT_MODEL}"}


# ---------- text-to-speech ----------

def voice_for(lang: str) -> str:
    return VOICES.get(lang, VOICES["hi"])


def tts_key(text: str, lang: str = "hi") -> str:
    return hashlib.sha256(f"{TTS_MODEL}|{voice_for(lang)}|{lang}|{text.strip()}".encode()).hexdigest()[:32]


def cached_audio(key: str) -> Path | None:
    for folder in (DEMO_AUDIO, RUNTIME_AUDIO):
        path = folder / f"{key}.mp3"
        if path.exists():
            return path
    return None


def _tts_body(text: str, lang: str) -> dict:
    return {"text": text.strip()[:MAX_TTS_CHARS], "language_code": TTS_LANG.get(lang, "hi-IN"),
            "model": TTS_MODEL, "speaker": voice_for(lang), "output_audio_codec": "mp3",
            "speech_sample_rate": 24000}


async def synthesize(text: str, lang: str = "hi", folder: Path | None = None,
                     http: httpx.AsyncClient | None = None) -> Path:
    """Whole MP3 for `text`, from cache or Sarvam (used by the precache script and tests)."""
    if not text.strip():
        raise VoiceError("bad_audio", "nothing to say")
    key = tts_key(text, lang)
    if path := cached_audio(key):
        return path
    api_key = _key()
    try:
        async with _client(http) as client:
            resp = await client.post(f"{SARVAM}/text-to-speech/stream", headers={"api-subscription-key": api_key},
                                     json=_tts_body(text, lang))
    except httpx.HTTPError as e:
        raise VoiceError("network", f"Sarvam unreachable: {type(e).__name__}") from e
    _raise_for(resp, "TTS")
    target = folder or RUNTIME_AUDIO
    target.mkdir(parents=True, exist_ok=True)
    path = target / f"{key}.mp3"
    path.write_bytes(resp.content)
    return path


async def open_stream(text: str, lang: str = "hi",
                      http: httpx.AsyncClient | None = None) -> AsyncIterator[bytes]:
    """Start Sarvam streaming TTS. Errors are raised *before* the first byte (so the API can still
    answer 503); the returned iterator yields MP3 chunks and caches the full file at the end."""
    if not text.strip():
        raise VoiceError("bad_audio", "nothing to say")
    api_key = _key()
    client = http or httpx.AsyncClient(timeout=httpx.Timeout(30, connect=5))
    try:
        req = client.build_request("POST", f"{SARVAM}/text-to-speech/stream",
                                   headers={"api-subscription-key": api_key}, json=_tts_body(text, lang))
        resp = await client.send(req, stream=True)
    except httpx.HTTPError as e:
        if http is None:
            await client.aclose()
        raise VoiceError("network", f"Sarvam unreachable: {type(e).__name__}") from e
    if resp.status_code >= 400:
        await resp.aread()
        await resp.aclose()
        if http is None:
            await client.aclose()
        _raise_for(resp, "TTS")

    async def chunks() -> AsyncIterator[bytes]:
        buf = bytearray()
        try:
            async for chunk in resp.aiter_bytes():
                buf.extend(chunk)
                yield chunk
            RUNTIME_AUDIO.mkdir(parents=True, exist_ok=True)
            (RUNTIME_AUDIO / f"{tts_key(text, lang)}.mp3").write_bytes(bytes(buf))
        finally:
            await resp.aclose()
            if http is None:
                await client.aclose()
    return chunks()


class _client:
    """Use the given client (tests) or a short-lived one."""

    def __init__(self, http: httpx.AsyncClient | None) -> None:
        self.http, self.own = http, http is None

    async def __aenter__(self) -> httpx.AsyncClient:
        if self.own:
            self.http = httpx.AsyncClient(timeout=httpx.Timeout(30, connect=5))
        return self.http

    async def __aexit__(self, *exc) -> None:
        if self.own:
            await self.http.aclose()


# Replies the web app should speak are registered here, so it can fetch /tts/{key}.mp3 by id.
_texts: dict[str, tuple[str, str]] = {}


def register(text: str, lang: str = "hi") -> str:
    key = tts_key(text, lang)
    _texts[key] = (text, lang)
    if len(_texts) > 2000:  # bounded: oldest first
        _texts.pop(next(iter(_texts)))
    return key


def registered(key: str) -> tuple[str, str] | None:
    return _texts.get(key)
