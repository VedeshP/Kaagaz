"""Voice layer with a fake Sarvam (httpx.MockTransport) and real ffmpeg; no credits are spent."""

from __future__ import annotations

import asyncio
import json
import subprocess

import httpx
import pytest
from fastapi.testclient import TestClient

from agent import config as agent_config
from agent import voice
from agent.core import GREETING, Agent
from agent.llm import Reply, ScriptedLLM
from agent.main import app


def tone(seconds: float, fmt: str = "webm") -> bytes:
    """A real browser-like recording (Opus in WebM) made with ffmpeg."""
    codec = ["-c:a", "libopus"] if fmt == "webm" else []
    return subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                           f"sine=frequency=440:duration={seconds}", *codec, "-f", fmt, "pipe:1"],
                          capture_output=True, check=True).stdout


@pytest.fixture()
def key(monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")


@pytest.fixture()
def audio_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(voice, "DEMO_AUDIO", tmp_path / "demo")
    monkeypatch.setattr(voice, "RUNTIME_AUDIO", tmp_path / "runtime")
    return tmp_path


def fake_sarvam(seen: list, stt_status: int = 200, tts_status: int = 200, transcript: str = "मुझे आय प्रमाण पत्र चाहिए"):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.headers["api-subscription-key"] == "test-key"
        if request.url.path == "/speech-to-text":
            if stt_status != 200:
                return httpx.Response(stt_status, json={"error": "x"})
            return httpx.Response(200, json={"request_id": "r", "transcript": transcript, "language_code": "hi-IN"})
        if request.url.path == "/text-to-speech/stream":
            if tts_status != 200:
                return httpx.Response(tts_status, json={"error": "x"})
            return httpx.Response(200, content=b"ID3fake-mp3-bytes", headers={"content-type": "audio/mpeg"})
        return httpx.Response(404)
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# ---------- speech-to-text ----------

def test_transcribe_converts_to_wav16k_and_sends_keyterms(key):
    seen: list = []
    res = asyncio.run(voice.transcribe(tone(2), "hi", http=fake_sarvam(seen)))
    assert res["text"] == "मुझे आय प्रमाण पत्र चाहिए" and res["provider"] == "sarvam:saaras:v4"
    assert 1.8 <= res["audio_seconds"] <= 2.2
    body = seen[0].content
    assert b'name="model"\r\n\r\nsaaras:v4' in body and b'name="mode"\r\n\r\ncodemix' in body
    assert b"RIFF" in body and "आय प्रमाण पत्र".encode() in body  # WAV upload + Hindi keyterms


@pytest.mark.parametrize("status,code", [(402, "credits_exhausted"), (429, "rate_limited"), (401, "no_key"),
                                         (500, "provider_error")])
def test_transcribe_maps_provider_errors(key, status, code):
    with pytest.raises(voice.VoiceError) as e:
        asyncio.run(voice.transcribe(tone(1), http=fake_sarvam([], stt_status=status)))
    assert e.value.code == code


def test_transcribe_rejects_bad_audio_long_clips_and_missing_key(key, monkeypatch):
    with pytest.raises(voice.VoiceError) as e:
        asyncio.run(voice.transcribe(b"not audio", http=fake_sarvam([])))
    assert e.value.code == "bad_audio"
    with pytest.raises(voice.VoiceError) as e:
        asyncio.run(voice.transcribe(tone(31), http=fake_sarvam([])))
    assert e.value.code == "too_long"
    monkeypatch.delenv("SARVAM_API_KEY")
    with pytest.raises(voice.VoiceError) as e:
        asyncio.run(voice.transcribe(tone(1), http=fake_sarvam([])))
    assert e.value.code == "no_key"


# ---------- text-to-speech ----------

def test_synthesize_caches_and_prefers_demo_audio(key, audio_dirs):
    seen: list = []
    path = asyncio.run(voice.synthesize("नमस्ते", "hi", http=fake_sarvam(seen)))
    assert path.read_bytes() == b"ID3fake-mp3-bytes" and path.parent == voice.RUNTIME_AUDIO
    asyncio.run(voice.synthesize("नमस्ते", "hi", http=fake_sarvam(seen)))
    assert len(seen) == 1  # second call served from cache
    body = json.loads(seen[0].content)
    assert body["model"] == "bulbul:v4-flash" and body["speaker"] == voice.VOICES["hi"]
    assert body["language_code"] == "hi-IN" and body["output_audio_codec"] == "mp3"
    demo = asyncio.run(voice.synthesize("धन्यवाद", "hi", folder=voice.DEMO_AUDIO, http=fake_sarvam(seen)))
    assert voice.cached_audio(voice.tts_key("धन्यवाद")) == demo


def test_stream_errors_before_first_byte_and_caches_on_success(key, audio_dirs):
    with pytest.raises(voice.VoiceError) as e:
        asyncio.run(voice.open_stream("नमस्ते", http=fake_sarvam([], tts_status=402)))
    assert e.value.code == "credits_exhausted"

    async def collect():
        chunks = await voice.open_stream("नमस्ते", http=fake_sarvam([]))
        return b"".join([c async for c in chunks])
    assert asyncio.run(collect()) == b"ID3fake-mp3-bytes"
    assert voice.cached_audio(voice.tts_key("नमस्ते")) is not None


def test_tts_key_depends_on_text_and_language():
    assert voice.tts_key("नमस्ते", "hi") == voice.tts_key(" नमस्ते ", "hi")
    assert voice.tts_key("नमस्ते", "hi") != voice.tts_key("नमस्ते", "en")


# ---------- HTTP API ----------

@pytest.fixture()
def client(tmp_path, monkeypatch, audio_dirs):
    monkeypatch.setattr(agent_config, "SESSIONS_DIR", tmp_path / "sessions")
    monkeypatch.setattr(agent_config, "OUTPUT_DIR", tmp_path / "output")

    class NoMCP:
        url = "none"

        async def list_tools(self):
            return []

        async def call(self, name, args):
            return {}
    app.state.agent = Agent(ScriptedLLM([Reply(text="आपका पूरा नाम क्या है?")]), NoMCP())
    with TestClient(app) as c:
        yield c
    del app.state.agent


def test_api_falls_back_to_browser_without_key(client, monkeypatch):
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    r = client.post("/stt", files={"audio": ("a.webm", tone(1), "audio/webm")})
    assert r.status_code == 503 and r.json() == {"error": "no_key", "message": "SARVAM_API_KEY is not set",
                                                 "fallback": "browser"}
    r = client.post("/tts", json={"text": "नमस्ते"})
    assert r.status_code == 503 and r.json()["fallback"] == "browser"
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")  # undecodable audio fails before any network call
    r = client.post("/stt", files={"audio": ("a.webm", b"junk", "audio/webm")})
    assert r.status_code == 400 and r.json()["fallback"] == "retry"


def test_session_greeting_chat_audio_url_and_cached_tts(client, audio_dirs):
    s = client.post("/session", json={"lang": "hi"}).json()
    assert s["greeting"] == GREETING["hi"] and s["greeting_audio_url"].startswith("/tts/")
    # A pre-rendered greeting is served from the demo cache without any provider call.
    voice.DEMO_AUDIO.mkdir(parents=True)
    (voice.DEMO_AUDIO / f"{voice.tts_key(GREETING['hi'])}.mp3").write_bytes(b"ID3greeting")
    r = client.get(s["greeting_audio_url"])
    assert r.status_code == 200 and r.content == b"ID3greeting" and r.headers["x-kaagaz-audio"] == "cached"

    chat = client.post("/chat", json={"session_id": s["session_id"], "text": "नमस्ते"}).json()
    assert chat["reply"] == "आपका पूरा नाम क्या है?" and chat["audio_url"] == f"/tts/{voice.tts_key(chat['reply'])}.mp3"
    assert client.get("/tts/" + "0" * 32 + ".mp3").status_code == 404
    assert client.get("/tts/bad.mp3").status_code == 400


def test_voice_turn_transcribes_then_chats(client, monkeypatch):
    async def fake_transcribe(data, lang="hi", mode="codemix", http=None):
        return {"text": "नमस्ते", "language_code": "hi-IN", "audio_seconds": 1.0, "seconds": 0.1,
                "provider": "fake"}
    monkeypatch.setattr(voice, "transcribe", fake_transcribe)
    sid = client.post("/session", json={}).json()["session_id"]
    r = client.post("/voice", files={"audio": ("a.webm", b"x", "audio/webm")}, data={"session_id": sid}).json()
    assert r["transcript"]["text"] == "नमस्ते" and r["reply"] == "आपका पूरा नाम क्या है?" and r["audio_url"]

    async def silent(data, lang="hi", mode="codemix", http=None):
        return {"text": "", "language_code": None, "audio_seconds": 1.0, "seconds": 0.1, "provider": "fake"}
    monkeypatch.setattr(voice, "transcribe", silent)
    r = client.post("/voice", files={"audio": ("a.webm", b"x", "audio/webm")}, data={"session_id": sid})
    assert r.status_code == 400 and r.json()["error"] == "no_speech" and r.json()["audio_url"]


def test_web_mount_does_not_shadow_api(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code in (200, 302, 307)
    assert client.get("/health").json()["ok"] is True
    assert client.post("/session", json={}).status_code == 200
