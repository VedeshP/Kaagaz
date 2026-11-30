"""Phase 5 done-criteria: UC1 and UC2 end to end by typing, through the agent's HTTP API.

Real govapi + MCP server (subprocesses), real tools, real PDF. The LLM is scripted (no network),
so this tests the plumbing: session state, argument filling, uploads -> extraction, UI events,
submit, PDF. Document reading uses the labelled ground-truth replay of the demo images.
"""

from __future__ import annotations

import json
import os

import pytest
from fastapi.testclient import TestClient

from agent import config as agent_config
from agent.core import ALL_OK, Agent
from agent.llm import GeminiLLM, GroqLLM, Reply, ScriptedLLM, clean_schema
from agent.main import app
from agent.mcp_client import MCP
from vision import store as image_store

from .conftest import PERSONAS, ROOT
from .servers import dump_logs, running_stack
from .test_personas import answers_for

pytestmark = pytest.mark.skipif(os.getenv("KAAGAZ_SKIP_SMOKE") == "1", reason="KAAGAZ_SKIP_SMOKE=1")


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    with running_stack(tmp_path_factory.mktemp("agent"), extra_env={"KAAGAZ_VISION_PROVIDERS": "groundtruth"}) as s:
        yield s


@pytest.fixture()
def client_for(stack, tmp_path, monkeypatch):
    monkeypatch.setattr(agent_config, "GOVAPI_URL", stack["gov"])
    monkeypatch.setattr(agent_config, "OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setattr(agent_config, "SESSIONS_DIR", tmp_path / "sessions")
    monkeypatch.setattr(image_store, "UPLOADS", tmp_path / "uploads")

    opened: list[TestClient] = []

    def make(script: list) -> tuple[TestClient, ScriptedLLM]:
        llm = ScriptedLLM(script)
        app.state.agent = Agent(llm, MCP(stack["mcp"]))
        client = TestClient(app)
        client.__enter__()  # one event loop for all requests, like a real server
        opened.append(client)
        return client, llm
    yield make
    for client in opened:
        client.__exit__(None, None, None)
    del app.state.agent


def call(name: str, args: dict | None = None, i: int = 0) -> dict:
    return {"id": f"c{i}_{name}", "name": name, "args": args or {}}


def tools(*calls) -> Reply:
    return Reply(text=None, tool_calls=[call(n, a, i) for i, (n, a) in enumerate(calls)], model="scripted")


def last_result(messages: list[dict], name: str) -> dict:
    return next(m["result"] for m in reversed(messages) if m["role"] == "tool" and m["name"] == name)


def upload(client: TestClient, session_id: str, persona: str, filename: str, doc_type: str) -> dict:
    data = (ROOT / "data" / "documents" / persona / filename).read_bytes()
    r = client.post("/upload", files={"file": (filename, data, "image/png")},
                    data={"session_id": session_id, "doc_type": doc_type})
    assert r.status_code == 200, r.text
    return {"image_id": r.json()["image_id"], "doc_type": doc_type}


def _conversation(client_for, persona_id: str, docs: list[tuple[str, str]], stack) -> dict:
    persona = next(p for p in PERSONAS["personas"] if p["id"] == persona_id)
    answers = answers_for(persona)
    script = [
        # turn 1: need -> service, prerequisites, first question
        tools(("list_services", {})),
        tools(("set_service", {"service_id": "income_certificate"}),
              ("resolve_prerequisites", {"service_id": "income_certificate"}),
              ("income_certificate__questions", {})),
        lambda m, t: Reply(text=last_result(m, "income_certificate__questions")["next"][0]["ask_hi"]),
        # turn 2: answers + place -> documents checklist
        tools(("save_answers", {"answers": answers}),
              ("resolve_location", {"text": f"{answers['tehsil']}, {answers['district']}"})),
        tools(("income_certificate__questions", {}), ("income_certificate__required_documents", {})),
        lambda m, t: Reply(text="अब अपने कागज़ों की फ़ोटो भेजिए।"),
        # turn 3: uploads -> precheck (answers/documents filled by the server)
        tools(("income_certificate__precheck", {})),
        lambda m, t: Reply(text=next((i["fix_hi"] for i in last_result(m, "income_certificate__precheck")["issues"]
                                      if i.get("fix_hi")), "सब कागज़ सही हैं।")),
        # turn 4: submit
        tools(("income_certificate__submit", {})),
        lambda m, t: Reply(text="आपका आवेदन सही तरीके से तैयार है। संख्या: "
                                + (last_result(m, "income_certificate__submit").get("application") or {}).get("id", "-")),
        # turn 5: status
        lambda m, t: tools(("get_application_status", {"application_id": json.loads(
            m[-1]["text"].split("\n")[0][len("[STATE] "):])["application_id"]})),
        lambda m, t: Reply(text=last_result(m, "get_application_status")["status_hi"]),
    ]
    client, llm = client_for(script)
    try:
        sid = client.post("/session", json={"lang": "hi"}).json()["session_id"]
        t1 = client.post("/chat", json={"session_id": sid, "text": "मुझे आय प्रमाण पत्र बनवाना है, स्कॉलरशिप के लिए"}).json()
        t2 = client.post("/chat", json={"session_id": sid, "text": "मेरा नाम ... (सारे जवाब)"}).json()
        ups = [upload(client, sid, persona_id, f, d) for f, d in docs]
        t3 = client.post("/chat", json={"session_id": sid, "text": "", "uploads": ups}).json()
        t4 = client.post("/chat", json={"session_id": sid, "text": "ठीक है, जमा कर दीजिए"}).json()
        t5 = client.post("/chat", json={"session_id": sid, "text": "मेरा आवेदन कहाँ तक पहुँचा?"}).json()
    except BaseException:
        dump_logs(stack["logs"])
        raise
    return {"client": client, "llm": llm, "sid": sid, "turns": [t1, t2, t3, t4, t5]}


def _events(turn: dict, kind: str) -> list[dict]:
    return [e for e in turn["events"] if e["type"] == kind]


def test_uc1_happy_path_by_typing(client_for, stack):
    r = _conversation(client_for, "p1_happy", [("id_card.png", "aadhaar"), ("ration_card.png", "ration_card"),
                                                ("self_declaration.png", "self_declaration")], stack)
    t1, t2, t3, t4, t5 = r["turns"]
    assert all(t["tool_calls"] and all(c["ok"] for c in t["tool_calls"]) for t in r["turns"]), r["turns"]
    assert t1["reply"].startswith("आपका पूरा नाम")  # first question, in Hindi, from the spec
    assert t1["session"]["service_id"] == "income_certificate"

    loc = _events(t2, "location")[0]["location"]
    assert loc["subdistrict"]["name_en"] == "Sidhauli" and loc["district"]["name_en"] == "Sitapur"
    checklist = _events(t2, "checklist")[0]["documents"]
    assert {d["id"] for d in checklist} >= {"aadhaar", "ration_card", "income_proof"}

    assert len(_events(t3, "document")) == 3
    issues = _events(t3, "issues")[0]
    assert issues["ok"] is True and issues["issues"] == []
    assert t3["reply"] == ALL_OK["hi"]  # spoken from the precheck result, not the model

    app_event = _events(t4, "application")[0]
    assert app_event["application"]["id"].startswith("UP-INC-") and app_event["next_steps"]["fee_inr"] == 20
    pdf = r["client"].get(app_event["pdf_url"])
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert t4["session"]["stage"] == "submitted"
    assert t5["reply"] == "जमा हो गया"

    # The model never had to send answers or document fields: the server filled them.
    submit_args = next(c for m in r["llm"].seen[-3] if m["role"] == "assistant"
                       for c in m.get("tool_calls", []) if c["name"] == "income_certificate__submit")["args"]
    assert submit_args == {}


def test_uc2_name_mismatch_caught_before_submission(client_for, stack):
    r = _conversation(client_for, "p2_name_mismatch",
                      [("id_card.png", "aadhaar"), ("ration_card_phone_photo.png", "ration_card"),
                       ("salary_slip.png", "salary_slip")], stack)
    t3, t4 = r["turns"][2], r["turns"][3]
    issue = next(i for i in _events(t3, "issues")[0]["issues"] if i["code"] == "name_mismatch")
    assert issue["severity"] == "warning" and issue["details"]["initials_only"]
    assert "शपथ पत्र" in t3["reply"] and "Ramesh K. Verma" in t3["reply"]  # the Hindi fix, with both names
    ration = t3["session"]["documents"]["ration_card"]["fields"]
    assert ration["head_name"] == "Ramesh K. Verma"
    if _events(t3, "issues")[0]["ok"]:  # warnings only -> the citizen may still submit
        assert _events(t4, "application")


def test_out_of_scope_and_llm_outage(client_for):
    client, _ = client_for([tools(("list_services", {})),
                            lambda m, t: Reply(text="अभी मैं पासपोर्ट में मदद नहीं कर सकता।")])
    sid = client.post("/session", json={}).json()["session_id"]
    r = client.post("/chat", json={"session_id": sid, "text": "passport banwana hai"}).json()
    assert "पासपोर्ट" in r["reply"]

    def boom(m, t):
        raise RuntimeError("all LLM providers failed")
    client, _ = client_for([boom])
    sid = client.post("/session", json={}).json()["session_id"]
    r = client.post("/chat", json={"session_id": sid, "text": "नमस्ते"}).json()
    assert r["reply"].startswith("माफ़ कीजिए") and _events(r, "error")
    assert client.post("/chat", json={"session_id": "nope", "text": "x"}).status_code == 404


def test_upload_rejects_non_images(client_for):
    client, _ = client_for([])
    r = client.post("/upload", files={"file": ("x.txt", b"hello", "text/plain")})
    assert r.status_code == 400
    assert client.get("/pdf/..%2Fsecret").status_code in (400, 404)


# ---------- provider message conversion (no network) ----------

HISTORY = [
    {"role": "user", "text": "नमस्ते"},
    {"role": "assistant", "text": None, "tool_calls": [{"id": "a", "name": "list_services", "args": {}},
                                                       {"id": "b", "name": "set_service", "args": {"service_id": "x"}}]},
    {"role": "tool", "id": "a", "name": "list_services", "result": {"count": 1}},
    {"role": "tool", "id": "b", "name": "set_service", "result": {"ok": True}},
    {"role": "assistant", "text": "ठीक है", "tool_calls": []},
]


def test_gemini_history_groups_parallel_tool_results():
    contents = GeminiLLM("m")._contents(HISTORY)
    assert [c.role for c in contents] == ["user", "model", "user", "model"]
    assert [p.function_response.name for p in contents[2].parts] == ["list_services", "set_service"]
    assert contents[1].parts[1].function_call.args == {"service_id": "x"}


def test_groq_history_format():
    msgs = GroqLLM._messages("sys", HISTORY)
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "tool", "tool", "assistant"]
    assert msgs[2]["tool_calls"][1]["function"]["arguments"] == '{"service_id": "x"}'


def test_clean_schema_inlines_refs():
    schema = {"type": "object", "title": "T", "$defs": {"Doc": {"type": "object", "title": "Doc",
                                                                "properties": {"name": {"type": "string"}}}},
              "properties": {"doc": {"$ref": "#/$defs/Doc", "description": "d"}}}
    out = clean_schema(schema)
    assert "$defs" not in json.dumps(out) and "title" not in out
    assert out["properties"]["doc"] == {"type": "object", "properties": {"name": {"type": "string"}}, "description": "d"}


# ---------- agent helpers (no servers) ----------

from agent.core import map_answer_keys, speakable  # noqa: E402
from agent.session import Session  # noqa: E402

QUESTION_KEYS = ["applicant_name", "father_or_husband_name", "pin", "area_type", "income_source",
                 "annual_income", "tehsil", "mobile"]


def test_speakable_strips_markdown_lists_and_keys():
    text = "1. आपका नाम **रमेश** है।\n2. कृपया **annual_income** की पुष्टि करें।\n- ठीक (purpose_code)"
    assert speakable(text) == "आपका नाम रमेश है। कृपया की पुष्टि करें। ठीक"
    assert speakable('नाम ("Ramesh K. Verma") अलग है।') == 'नाम ("Ramesh K. Verma") अलग है।'


def test_map_answer_keys():
    out, renamed = map_answer_keys({"father_name": "x", "pincode": "226301", "rural_urban": "rural",
                                    "tehsil_name": "M", "mobile": "9", "pin": "226302"}, QUESTION_KEYS)
    assert out == {"father_or_husband_name": "x", "area_type": "rural", "tehsil": "M", "mobile": "9", "pin": "226302"}
    assert renamed["pincode"] == "pin"  # the real key's own value wins


def test_history_keeps_only_what_was_said_in_past_turns():
    s = Session(id="t")
    s.history = [
        {"role": "user", "text": "[STATE] {}\nनमस्ते"},
        {"role": "assistant", "text": None, "tool_calls": [{"id": "a", "name": "list_services", "args": {}}]},
        {"role": "tool", "id": "a", "name": "list_services", "result": {"count": 1}},
        {"role": "assistant", "text": "नाम बताइए", "tool_calls": []},
        {"role": "user", "text": "[STATE] {\"x\":1}\nरमेश"},
    ]
    h = Agent(ScriptedLLM([]), MCP("http://unused"))._history(s, turn_start=5)
    assert [m["role"] for m in h] == ["user", "assistant", "user"]
    assert h[0]["text"] == "नमस्ते" and h[-1]["text"].startswith("[STATE]")


class FakeMCP:
    url = "fake"

    def __init__(self):
        self.calls = []

    async def list_tools(self):
        return []

    async def call(self, name, args):
        self.calls.append(name)
        if name.endswith("__precheck"):
            return {"ok": True, "errors": 0, "warnings": 1, "issues": [
                {"code": "name_mismatch", "reason": "name_match:a~b", "severity": "warning",
                 "fix_hi": "शपथ पत्र लगाइए।", "fix_en": "Attach an affidavit."}]}
        return {}


def test_fallback_runs_precheck_when_documents_arrived(monkeypatch):
    import asyncio

    mcp = FakeMCP()
    agent = Agent(ScriptedLLM([]), mcp)

    async def spec(_):
        return {"questions": [{"key": "applicant_name"}]}
    monkeypatch.setattr(agent, "_spec", spec)
    s = Session(id="t", service_id="income_certificate", answers={"applicant_name": "x"},
                documents={"aadhaar": {"fields": {"name": "x"}}})
    reply = asyncio.run(agent.fallback_reply(s, [{"type": "document", "doc_id": "aadhaar"}]))
    assert reply == "शपथ पत्र लगाइए।" and mcp.calls == ["income_certificate__precheck"]


def test_fallback_speaks_status_with_officer_reason():
    import asyncio

    agent = Agent(ScriptedLLM([]), FakeMCP())
    s = Session(id="t", service_id="income_certificate", stage="submitted", application={"id": "UP-INC-2026-000001"})
    status = {"id": "UP-INC-2026-000001", "status": "rejected", "status_hi": "अस्वीकृत", "reason": "हस्ताक्षर नहीं हैं।"}
    reply = asyncio.run(agent.fallback_reply(s, [{"type": "status", "status": status}]))
    assert reply.startswith("आपका आवेदन UP-INC-2026-000001: अस्वीकृत।") and "हस्ताक्षर नहीं हैं।" in reply


def test_set_service_switches_to_missing_prerequisite(monkeypatch, specs):
    import asyncio

    agent = Agent(ScriptedLLM([]), FakeMCP())
    all_specs = {k: v.model_dump(mode="json") for k, v in specs.items()}

    async def spec(sid):
        return all_specs[sid]
    monkeypatch.setattr(agent, "_spec", spec)
    s = Session(id="t")
    events: list = []
    res = asyncio.run(agent.dispatch(s, "set_service", {"service_id": "widow_pension"}, events))
    assert res["service_id"] == "income_certificate" and s.goal_service == "widow_pension"
    assert s.service_id == "income_certificate" and "आय प्रमाण पत्र" in res["message_hi"]
    reply = asyncio.run(agent.fallback_reply(s, events))
    assert reply.startswith(res["message_hi"]) and "आपका पूरा नाम क्या है?" in reply  # explanation + first question
    res = asyncio.run(agent.dispatch(s, "set_service", {"service_id": "widow_pension",
                                                        "already_have_prerequisites": True}, events))
    assert res["service_id"] == "widow_pension" and s.goal_service is None


def test_speakable_keeps_only_the_first_of_many_questions():
    text = "आपकी जन्म तिथि क्या है? (YYYY-MM-DD)आपके पति का नाम क्या था?पति का देहांत कब हुआ? क्या शादी की है?"
    assert speakable(text) == "आपकी जन्म तिथि क्या है?"


def test_outcome_phrase_uses_tool_facts_only(monkeypatch, specs):
    import asyncio

    agent = Agent(ScriptedLLM([]), FakeMCP())
    all_specs = {k: v.model_dump(mode="json") for k, v in specs.items()}

    async def spec(sid):
        return all_specs[sid]
    monkeypatch.setattr(agent, "_spec", spec)
    s = Session(id="t", service_id="income_certificate", goal_service="widow_pension")
    events = [{"type": "application", "application": {"id": "UP-INC-2026-000009", "service_id": "income_certificate"},
               "next_steps": {"authority": "Tehsildar", "fee_inr": 20.0, "sla_days": 15}, "goal_service": "widow_pension"}]
    text = asyncio.run(agent.outcome_phrase(s, events))
    assert "UP-INC-2026-000009" in text and "फ़ीस 20 रुपये" in text and "तहसीलदार" in text and "15 दिन" in text
    assert all_specs["widow_pension"]["name_hi"] in text


def test_normalize_choices():
    from agent.core import normalize_choices
    qs = [{"key": "income_source", "type": "choice", "options": ["agriculture", "salary", "business", "labour", "pension", "other"]},
          {"key": "area_type", "type": "choice", "options": ["rural", "urban"]},
          {"key": "applicant_name", "type": "string"}]
    out = normalize_choices({"income_source": "खेती और मज़दूरी", "area_type": "गाँव", "applicant_name": "खेती राम"}, qs)
    assert out == {"income_source": "agriculture", "area_type": "rural", "applicant_name": "खेती राम"}
    assert normalize_choices({"income_source": ["labour", "agriculture"]}, qs)["income_source"] == "labour"
    assert normalize_choices({"income_source": "कुछ और"}, qs)["income_source"] == "other"
