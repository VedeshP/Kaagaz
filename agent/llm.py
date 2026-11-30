"""LLM providers behind one small interface, with fallback.

Neutral message format (stored in the session):
  {"role": "user", "text": str}
  {"role": "assistant", "text": str | None, "tool_calls": [{"id", "name", "args"}], "native": {...}}
  {"role": "tool", "id": str, "name": str, "result": dict}
`native` keeps provider-specific parts (Gemini thought signatures) so a provider can replay its
own turns exactly; other providers ignore it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from common import breaker

from . import config

log = logging.getLogger("kaagaz.llm")


@dataclass
class Reply:
    text: str | None
    tool_calls: list[dict] = field(default_factory=list)
    model: str = ""
    native: dict = field(default_factory=dict)


class LLM(Protocol):
    name: str

    async def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Reply: ...

# Providers that accept complete(..., force_tool=name) to make the model call that tool.
FORCED_TOOL_PROVIDERS = ("GeminiLLM", "GroqLLM", "FallbackLLM")


# ---------- schema clean-up ----------

_DROP = {"title", "$schema", "examples", "default"}


def clean_schema(schema: dict) -> dict:
    """Inline $defs/$ref and drop keys some providers reject. Tools come from MCP inputSchema."""
    defs = schema.get("$defs") or schema.get("definitions") or {}

    def walk(node: Any, depth: int = 0) -> Any:
        if isinstance(node, dict):
            if "$ref" in node and depth < 12:
                target = defs.get(node["$ref"].split("/")[-1], {})
                merged = {**target, **{k: v for k, v in node.items() if k != "$ref"}}
                return walk(merged, depth + 1)
            return {k: walk(v, depth) for k, v in node.items() if k not in _DROP and k not in ("$defs", "definitions")}
        if isinstance(node, list):
            return [walk(v, depth) for v in node]
        return node

    out = walk(schema)
    out.setdefault("type", "object")
    out.setdefault("properties", {})
    return out


# ---------- Gemini ----------

class GeminiLLM:
    def __init__(self, model: str) -> None:
        self.model, self.name = model, f"gemini:{model}"

    def _contents(self, messages: list[dict]):
        from google.genai import types

        contents = []
        for m in messages:
            if m["role"] == "user":
                contents.append(types.Content(role="user", parts=[types.Part(text=m["text"])]))
            elif m["role"] == "assistant":
                raw = (m.get("native") or {}).get(self.name)
                if raw:
                    contents.append(types.Content.model_validate(raw))
                    continue
                parts = [types.Part(text=m["text"])] if m.get("text") else []
                parts += [types.Part(function_call=types.FunctionCall(id=c["id"], name=c["name"], args=c["args"]))
                          for c in m.get("tool_calls", [])]
                contents.append(types.Content(role="model", parts=parts or [types.Part(text="")]))
            elif m["role"] == "tool":
                part = types.Part.from_function_response(name=m["name"], response={"result": m["result"]})
                part.function_response.id = m["id"]
                if contents and contents[-1].role == "user" and contents[-1].parts[0].function_response:
                    contents[-1].parts.append(part)  # parallel calls answer in one turn
                else:
                    contents.append(types.Content(role="user", parts=[part]))
        return contents

    async def complete(self, system: str, messages: list[dict], tools: list[dict],
                       force_tool: str | None = None) -> Reply:
        from google import genai
        from google.genai import types

        key = os.getenv("GEMINI_API_KEY")
        if not key:
            raise RuntimeError("GEMINI_API_KEY not set")
        client = genai.Client(api_key=key)
        decls = [types.FunctionDeclaration(name=t["name"], description=t["description"][:1000],
                                           parameters_json_schema=clean_schema(t["input_schema"])) for t in tools]
        cfg = types.GenerateContentConfig(
            system_instruction=system, temperature=0.3,
            tools=[types.Tool(function_declarations=decls)] if decls else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(
                mode="ANY", allowed_function_names=[force_tool])) if force_tool else None,
        )
        resp = await client.aio.models.generate_content(model=self.model, contents=self._contents(messages), config=cfg)
        cand = resp.candidates[0] if resp.candidates else None
        if cand is None or cand.content is None:
            raise RuntimeError(f"empty response ({getattr(cand, 'finish_reason', None)})")
        text = "".join(p.text for p in cand.content.parts or [] if p.text and not p.thought) or None
        calls = [{"id": p.function_call.id or f"call_{uuid.uuid4().hex[:8]}", "name": p.function_call.name,
                  "args": dict(p.function_call.args or {})}
                 for p in cand.content.parts or [] if p.function_call]
        native = {self.name: cand.content.model_dump(mode="json", exclude_none=True)}
        return Reply(text=text, tool_calls=calls, model=self.name, native=native)


# ---------- Groq (OpenAI-compatible) ----------

class GroqLLM:
    URL = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(self, model: str) -> None:
        self.model, self.name = model, f"groq:{model}"

    @staticmethod
    def _messages(system: str, messages: list[dict]) -> list[dict]:
        out = [{"role": "system", "content": system}]
        for m in messages:
            if m["role"] == "user":
                out.append({"role": "user", "content": m["text"]})
            elif m["role"] == "assistant":
                msg = {"role": "assistant", "content": m.get("text") or ""}
                if m.get("tool_calls"):
                    msg["tool_calls"] = [{"id": c["id"], "type": "function", "function": {
                        "name": c["name"], "arguments": json.dumps(c["args"], ensure_ascii=False)}}
                        for c in m["tool_calls"]]
                out.append(msg)
            elif m["role"] == "tool":
                out.append({"role": "tool", "tool_call_id": m["id"],
                            "content": json.dumps(m["result"], ensure_ascii=False)[:12000]})
        return out

    async def complete(self, system: str, messages: list[dict], tools: list[dict],
                       force_tool: str | None = None) -> Reply:
        key = os.getenv("GROQ_API_KEY")
        if not key:
            raise RuntimeError("GROQ_API_KEY not set")
        body = {"model": self.model, "temperature": 0.3, "messages": self._messages(system, messages)}
        if self.model.startswith("openai/gpt-oss"):
            body["reasoning_effort"] = "low"  # reasoning tokens count against the per-minute budget
        if tools:
            body["tools"] = [{"type": "function", "function": {
                "name": t["name"], "description": t["description"][:1000],
                "parameters": clean_schema(t["input_schema"])}} for t in tools]
            if force_tool:
                body["tool_choice"] = {"type": "function", "function": {"name": force_tool}}
        async with httpx.AsyncClient(timeout=60) as http:
            resp = await http.post(self.URL, json=body, headers={"Authorization": f"Bearer {key}"})
        resp.raise_for_status()
        msg = resp.json()["choices"][0]["message"]
        calls = [{"id": c["id"], "name": c["function"]["name"],
                  "args": json.loads(c["function"]["arguments"] or "{}")} for c in msg.get("tool_calls") or []]
        return Reply(text=msg.get("content") or None, tool_calls=calls, model=self.name)


# ---------- fallback ----------

RATE_LIMIT_WAIT = 8.0


class FallbackLLM:
    """Tries each provider in order; the first that answers wins for this call."""

    def __init__(self, providers: list[LLM]) -> None:
        self.providers = providers
        self.name = " > ".join(p.name for p in providers)
        self.last_errors: list[str] = []

    async def complete(self, system: str, messages: list[dict], tools: list[dict],
                       retry_on_rate_limit: bool = True, force_tool: str | None = None) -> Reply:
        self.last_errors = []
        for p in self.providers:
            if breaker.is_dead(p.name) and p is not self.providers[-1]:
                continue  # failed recently with a billing/auth error; try the next one
            try:
                if force_tool:
                    return await p.complete(system, messages, tools, force_tool=force_tool)
                return await p.complete(system, messages, tools)
            except Exception as e:  # noqa: BLE001 - any provider failure falls through
                breaker.record_failure(p.name, e)
                self.last_errors.append(f"{p.name}: {type(e).__name__}: {str(e)[:200]}")
                log.warning("LLM provider failed: %s", self.last_errors[-1])
        if retry_on_rate_limit and any("429" in e for e in self.last_errors):
            await asyncio.sleep(RATE_LIMIT_WAIT)  # free-tier per-minute budgets refill quickly
            errors = self.last_errors
            try:
                return await self.complete(system, messages, tools, retry_on_rate_limit=False, force_tool=force_tool)
            except RuntimeError:
                self.last_errors = errors + self.last_errors
        raise RuntimeError("all LLM providers failed: " + " | ".join(self.last_errors))


class ScriptedLLM:
    """Test double: returns queued replies; each item is a Reply or a callable(messages) -> Reply."""

    name = "scripted"

    def __init__(self, script: list) -> None:
        self.script = list(script)
        self.seen: list[list[dict]] = []

    async def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Reply:
        self.seen.append(list(messages))
        if not self.script:
            return Reply(text="(script finished)")
        item = self.script.pop(0)
        reply = item(messages, tools) if callable(item) else item
        await asyncio.sleep(0)
        return reply


def default_llm() -> FallbackLLM:
    providers: list[LLM] = [GeminiLLM(config.LLM_MODEL), GeminiLLM(config.LLM_FALLBACK_MODEL)]
    if os.getenv("GROQ_API_KEY"):
        providers += [GroqLLM(m) for m in config.GROQ_LLM_MODELS]
    return FallbackLLM(providers)
