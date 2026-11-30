"""Studio API, live MCP view, access key, rate limit, live transcription and the model-free fast path."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import httpx
import pytest
import websockets
from fastapi.testclient import TestClient

from agent import live_stt
from agent.core import NOT_WANTS, WANTS, Agent
from agent.llm import FallbackLLM, Reply
from agent.session import Session
from tests.servers import dump_logs, running_stack

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = sorted((ROOT / "specs" / "samples").glob("*.yaml"))
GOOD = [p for p in SAMPLES if not p.name.startswith("zz_")]


# ---------- samples, reset, access ----------

@pytest.mark.parametrize("path", SAMPLES, ids=lambda p: p.stem)
def test_samples_validate_except_the_broken_one(gov_client, path):
    res = gov_client.post("/services/specs/validate", content=path.read_bytes()).json()
    assert res["valid"] is (path in GOOD)
    if path not in GOOD:
        assert {e["loc"][0] for e in res["errors"]} == {"id", "questions", "checks", "eligibility"}


def test_upload_then_reset_can_be_repeated(gov_client):
    for _ in range(3):
        for path in GOOD:
            r = gov_client.post("/services/specs?publish=true", content=path.read_bytes())
            assert r.json()["result"] == "created" and r.json()["version"] == 1
        assert gov_client.post("/studio/reset").json()["reset"] is True
        left = gov_client.get("/services?status=all").json()
        assert {s["id"]: s["status"] for s in left} == {"income_certificate": "published", "widow_pension": "draft"}


def test_access_key_guards_the_officer_side_only(gov_client, monkeypatch):
    monkeypatch.setenv("KAAGAZ_STUDIO_KEY", "s3cret")
    body = GOOD[0].read_bytes()
    assert gov_client.get("/services").status_code == 200  # rules are public information
    assert gov_client.get("/applications").status_code == 401
    assert gov_client.post("/services/specs", content=body).status_code == 401
    assert gov_client.post("/studio/reset").status_code == 401
    assert gov_client.get("/studio/session").json()["ok"] is False
    assert gov_client.post("/services/specs", content=body, headers={"X-Kaagaz-Key": "wrong"}).status_code == 401
    assert gov_client.post("/services/specs", content=body, headers={"X-Kaagaz-Key": "s3cret"}).status_code == 200
    assert gov_client.post("/studio/session", json={"key": "nope"}).status_code == 401
    r = gov_client.post("/studio/session", json={"key": "s3cret"})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "s3cret" not in cookie
    assert gov_client.get("/applications").status_code == 200  # the cookie now unlocks it


def test_demo_user_is_limited(gov_client, monkeypatch):
    monkeypatch.setenv("KAAGAZ_STUDIO_KEY", "s3cret")
    assert gov_client.post("/studio/demo").status_code == 404  # off unless asked for
    monkeypatch.setenv("KAAGAZ_DEMO_LOGIN", "1")
    assert gov_client.get("/applications").status_code == 401
    officer = {"X-Kaagaz-Key": "s3cret"}
    ids = {}
    for who in ("Ramesh Kumar Verma", "अनिल कुमार यादव", "Some Real Visitor"):
        r = gov_client.post("/applications", headers=officer, json={"service_id": "income_certificate", "applicant_name": who})
        ids[who] = r.json()["id"]

    r = gov_client.post("/studio/demo")
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "s3cret" not in cookie
    s = gov_client.get("/studio/session").json()
    assert s["ok"] and s["role"] == "demo" and "s3cret" not in json.dumps(s)

    body = GOOD[0].read_bytes()
    assert gov_client.post("/services/specs?publish=true", content=body).status_code == 200
    assert gov_client.post("/services/widow_pension/publish").status_code == 200
    assert gov_client.get("/studio/samples").status_code == 200 and gov_client.get("/analytics/rejections").status_code == 200
    # only the fictional people are visible, and only they can be decided
    assert {a["applicant_name"] for a in gov_client.get("/applications").json()} == {"Ramesh Kumar Verma", "अनिल कुमार यादव"}
    other = ids["Some Real Visitor"]
    assert gov_client.get(f"/applications/{other}").status_code == 403
    assert gov_client.patch(f"/applications/{other}", json={"status": "approved"}).status_code == 403
    assert gov_client.patch(f"/applications/{ids['Ramesh Kumar Verma']}", json={"status": "approved"}).status_code == 200
    # everything else is refused
    assert gov_client.delete("/services/widow_pension").status_code == 403
    assert gov_client.post("/applications", json={"service_id": "income_certificate", "applicant_name": "x"}).status_code == 403
    assert gov_client.post("/studio/reset", json={"applications": True}).status_code == 403
    assert gov_client.post("/studio/live/call", json={"name": "extract_document"}).status_code == 403
    assert gov_client.post("/services/specs", content=b"#" * 100_001).status_code == 413
    assert gov_client.post("/studio/reset").status_code == 200
    # the officer still sees everything, and turning the demo off ends demo sessions
    assert len(gov_client.get("/applications", headers=officer).json()) == 3
    monkeypatch.setenv("KAAGAZ_DEMO_LOGIN", "")
    assert gov_client.get("/applications").status_code == 401


def test_demo_user_cannot_flood(gov_client, monkeypatch):
    from govapi import studio
    studio._demo_hits.clear()
    monkeypatch.setenv("KAAGAZ_STUDIO_KEY", "s3cret")
    monkeypatch.setenv("KAAGAZ_DEMO_LOGIN", "1")
    gov_client.post("/studio/demo")
    codes = [gov_client.post("/services/nope/publish").status_code for _ in range(studio.DEMO_WRITES_PER_MINUTE + 1)]
    assert set(codes[:-1]) == {404} and codes[-1] == 429
    studio._demo_hits.clear()


def test_demo_cookie_does_not_open_the_mcp_server(monkeypatch):
    from starlette.requests import Request

    from common import access
    monkeypatch.setenv("KAAGAZ_STUDIO_KEY", "s3cret")
    monkeypatch.setenv("KAAGAZ_DEMO_LOGIN", "1")
    cookie = f"{access.COOKIE}={access.demo_cookie_value()}".encode()
    request = Request({"type": "http", "headers": [(b"cookie", cookie)]})
    assert access.role(request) == "demo" and access.key_ok(request) is False


# ---------- live MCP view ----------

def test_publish_shows_up_live_within_a_second(tmp_path):
    with running_stack(tmp_path, poll=30) as stack:  # polling is too slow to explain it: the nudge must work
        base = stack["mcp"].removesuffix("/mcp")
        try:
            deadline = time.time() + 20
            while httpx.get(f"{base}/live/state").json()["services"] == [] and time.time() < deadline:
                time.sleep(0.2)
            before = httpx.get(f"{base}/live/state").json()
            # the stack's govapi is not told where the MCP server is, so play its part
            httpx.post(f"{stack['gov']}/services/specs?publish=true", content=GOOD[-1].read_bytes()).raise_for_status()
            httpx.post(f"{base}/live/refresh").raise_for_status()
            after = httpx.get(f"{base}/live/state").json()
            new = {t["name"] for t in after["tools"]} - {t["name"] for t in before["tools"]}
            assert len(new) == 5 and all(n.startswith("old_age_pension__") for n in new)
            kinds = [e["type"] for e in after["events"] if e["seq"] > before["seq"]]
            assert kinds == ["spec_detected", *["tool_registered"] * 5, "clients_notified"]

            got = []
            with httpx.stream("GET", f"{base}/live/events?after={before["seq"]}", timeout=30) as r:
                for line in r.iter_lines():
                    if line.startswith("data:"):
                        got.append(json.loads(line[5:])["type"])
                    if len(got) == 7:
                        break
            assert got == kinds

            call = httpx.post(f"{base}/live/call", timeout=30, json={"name": "old_age_pension__questions",
                                                         "arguments": {"limit": 1}}).json()
            assert call["ok"] is True and "applicant_name" in json.dumps(call["result"])
            assert httpx.post(f"{base}/live/call", json={"name": "nope"}, timeout=30).json()["ok"] is False
            assert httpx.post(f"{base}/live/call", content=b"x").status_code == 400
        except Exception:
            dump_logs(stack["logs"])
            raise


# ---------- agent: rate limit, specimens ----------

def test_rate_limit_counts_only_costly_calls(monkeypatch):
    from agent.main import app
    monkeypatch.setenv("KAAGAZ_RATE_LIMIT", "2")
    with TestClient(app) as c:
        hdr = {"x-forwarded-for": "9.9.9.9, 203.0.113.7"}
        codes = [c.post("/chat", json={"session_id": "x", "text": "a"}, headers=hdr).status_code for _ in range(3)]
        assert codes == [404, 404, 429]
        assert c.post("/chat", json={"session_id": "x", "text": "a"},
                      headers={"x-forwarded-for": "1.2.3.4, 203.0.113.7"}).status_code == 429  # spoofing does not help
        assert c.get("/specimens", headers=hdr).status_code == 200


def test_specimens_are_served_and_paths_are_safe():
    from agent.main import app
    with TestClient(app) as c:
        people = c.get("/specimens").json()
        assert len(people) == 4
        for doc in (d for p in people for d in p["documents"]):
            assert c.get(doc["url"]).headers["content-type"] == "image/png"
        assert c.get("/specimens/..%2f..%2fx/id_card.png").status_code == 404


# ---------- live transcription ----------

def test_realtime_events_are_translated():
    assert live_stt.translate({"event": "transcript.partial", "text": "मुझे आय"}) == {"type": "partial", "text": "मुझे आय"}
    assert live_stt.translate({"event": "transcript.final", "text": "मुझे आय "}) == {"type": "final", "text": "मुझे आय"}
    assert live_stt.translate({"event": "transcript.partial", "text": ""}) is None
    assert live_stt.translate({"event": "vad.speech_start"}) == {"type": "speech_start"}
    assert live_stt.translate({"event": "error", "code": "chunk_too_large", "is_fatal": False}) is None
    for code, expected in (("invalid_subscription_key", "no_key"), ("rate_limit", "rate_limited"),
                           ("insufficient_quota", "credits_exhausted"), ("boom", "provider_error")):
        assert live_stt.translate({"event": "error", "code": code, "is_fatal": True})["error"] == expected


def test_ws_stt_without_key_tells_the_browser_to_take_over(monkeypatch):
    from agent.main import app
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    with TestClient(app) as c, c.websocket_connect("/ws/stt?lang=hi") as ws:
        assert ws.receive_json() == {"type": "error", "error": "no_key", "fallback": "browser"}


def test_ws_stt_relays_audio_and_partials(monkeypatch):
    """Against a fake Sarvam realtime server in this process."""
    import threading

    from agent.main import app
    seen: dict = {"audio": 0}

    async def fake(ws):
        seen["key"], seen["path"] = ws.request.headers.get("api-subscription-key"), ws.request.path
        await ws.send(json.dumps({"event": "session.begin"}))
        async for raw in ws:
            m = json.loads(raw)
            if m["event"] == "audio_input":
                seen["audio"] += 1
                await ws.send(json.dumps({"event": "transcript.partial", "text": "मुझे"}))
            elif m["event"] == "end":
                await ws.send(json.dumps({"event": "transcript.final", "text": "मुझे पेंशन चाहिए"}))
                await ws.send(json.dumps({"event": "session.end"}))

    started, loop = threading.Event(), asyncio.new_event_loop()

    async def serve():
        server = await websockets.serve(fake, "127.0.0.1", 0)
        seen["port"] = server.sockets[0].getsockname()[1]
        started.set()

    threading.Thread(target=lambda: (loop.create_task(serve()), loop.run_forever()), daemon=True).start()
    assert started.wait(5)
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(live_stt, "URL", f"ws://127.0.0.1:{seen['port']}/ws")
    with TestClient(app) as c, c.websocket_connect("/ws/stt?lang=hi") as ws:
        assert ws.receive_json() == {"type": "ready"}
        ws.send_bytes(b"\0" * 3200)
        assert ws.receive_json() == {"type": "partial", "text": "मुझे"}
        ws.send_text(json.dumps({"type": "stop"}))
        assert ws.receive_json() == {"type": "final", "text": "मुझे पेंशन चाहिए"}
        assert ws.receive_json() == {"type": "done"}
    loop.call_soon_threadsafe(loop.stop)
    assert seen["key"] == "test-key" and seen["audio"] == 1
    assert "language_code=hi-IN" in seen["path"] and "saaras%3Av4" in seen["path"]


# ---------- turns that need no conversation model ----------

@pytest.mark.parametrize("text,wants", [
    ("मुझे आय प्रमाण पत्र बनवाना है", True), ("mujhe income certificate chahiye", True),
    ("I want to apply for Income Certificate.", True),
    ("मेरे पास आय प्रमाण पत्र है, पेंशन चाहिए", False), ("मुझे आय प्रमाण पत्र नहीं चाहिए", False),
    ("आय प्रमाण पत्र की स्थिति चाहिए", False), ("आय प्रमाण पत्र क्या होता है", False)])
def test_service_intent(text, wants):
    assert bool(WANTS.search(text) and not NOT_WANTS.search(text)) is wants


class OneExtraction:
    """Answers only forced save_answers calls; a conversation call would fail the test."""

    name = "fake"

    def __init__(self, answers: dict) -> None:
        self.answers = answers

    async def complete(self, system, messages, tools, force_tool=None):
        assert force_tool == "save_answers", "the conversation model must not be needed for this turn"
        return Reply(text="", tool_calls=[{"id": "1", "name": "save_answers", "args": {"answers": self.answers}}])


class FakeMCP:
    url = "none"

    async def list_tools(self):
        return []

    async def call(self, name, args):
        if name == "list_services":
            return {"services": [{"id": "income_certificate", "name_hi": "आय प्रमाण पत्र", "name_en": "Income Certificate"}]}
        return {}


def quick_agent(specs, answers) -> Agent:
    agent = Agent(FallbackLLM([OneExtraction(answers)]), FakeMCP())

    async def spec(sid):
        return specs[sid].model_dump(mode="json")
    agent._spec = spec
    return agent


def test_first_message_and_answers_skip_the_conversation_model(specs):
    agent, s = quick_agent(specs, {"purpose": "scholarship"}), Session(id="q")
    r = asyncio.run(agent.run_turn(s, "मुझे आय प्रमाण पत्र बनवाना है, बेटे की स्कॉलरशिप के लिए।"))
    qs = {q.key: q for q in specs["income_certificate"].questions}
    assert r["model"] == "rules" and s.service_id == "income_certificate"
    assert r["reply"] == qs["applicant_name"].ask_hi and s.answers["purpose"] == "scholarship"
    assert s.history[-1] == {"role": "assistant", "text": r["reply"], "tool_calls": []}


def test_dropped_choice_is_recovered_only_for_the_question_asked(specs):
    qs = {q.key: q for q in specs["income_certificate"].questions}
    known = {k: "x" for k, q in qs.items() if q.required and k != "income_source"}
    agent = quick_agent(specs, {"annual_income": 72000})
    s = Session(id="q5", service_id="income_certificate", stage="collecting_answers", answers=dict(known),
                history=[{"role": "assistant", "text": qs["income_source"].ask_hi, "tool_calls": []}])
    asyncio.run(agent.run_turn(s, "खेती और मज़दूरी करते हैं, साल की कमाई 72000 रुपये।"))
    assert s.answers["income_source"] == "agriculture"
    other = Session(id="q6", service_id="income_certificate", stage="collecting_answers", answers=dict(known),
                    history=[{"role": "assistant", "text": "कुछ और बताइए।", "tool_calls": []}])
    asyncio.run(agent.run_turn(other, "पेंशन के लिए चाहिए।"))
    assert "income_source" not in other.answers


def test_a_status_question_never_submits(specs):
    agent, s = quick_agent(specs, {}), Session(id="q3", service_id="income_certificate", stage="ready",
                                               last_precheck={"ok": True, "issues": []})
    r = asyncio.run(agent.run_turn(s, "मेरा आवेदन कहाँ तक पहुँचा?"))
    assert r["model"] == "rules" and "अभी जमा नहीं हुआ" in r["reply"] and s.application is None
    blocked = asyncio.run(agent.dispatch(s, "income_certificate__submit", {}, []))  # even if a model insists
    assert blocked["error"] == "no_consent"


@pytest.mark.parametrize("text,asked,submits", [
    ("हाँ, जमा कर दीजिए", "", True), ("haan", "क्या मैं जमा कर दूँ?", True), ("yes submit it", "", True),
    ("हाँ", "क्या आप गाँव में रहते हैं?", False), ("अभी जमा मत कीजिए", "", False),
    ("जमा करने में कितनी फ़ीस लगेगी?", "", False), ("नहीं", "क्या मैं जमा कर दूँ?", False)])
def test_submit_needs_clear_consent(specs, text, asked, submits):
    agent = quick_agent(specs, {})
    s = Session(id="q4", service_id="income_certificate", stage="ready", last_precheck={"ok": True, "issues": []},
                history=[{"role": "assistant", "text": asked, "tool_calls": []}])
    called = []

    async def call(name, args):
        called.append(name)
        return {}
    agent.mcp.call = call
    asyncio.run(agent.run_turn(s, text))
    assert ("income_certificate__submit" in called) is submits


def test_questions_still_go_to_the_model(specs):
    agent, s = quick_agent(specs, {}), Session(id="q2", service_id="income_certificate", stage="collecting_answers")
    r = asyncio.run(agent.run_turn(s, "लेखपाल कौन होता है?"))
    assert r["model"] != "rules"
