"""extract_document: image -> {fields, confidence} under a per-document JSON schema.

Providers, in order (each failure falls through to the next):
1. Gemini `KAAGAZ_VISION_MODEL` (default gemini-3.8-flash)
2. Gemini `KAAGAZ_VISION_FALLBACK_MODEL` (default gemini-3.5-flash-lite)
3. Groq `KAAGAZ_GROQ_VISION_MODEL` (default qwen/qwen3.8-27b), if GROQ_API_KEY is set

Results are cached by sha256(image bytes, doc type, prompt version):
- demo images (data/documents/) -> data/documents/extractions/ (committed: zero vision calls on stage)
- uploads -> data/cache/extract/ (git-ignored)
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

from common import breaker
from common.masking import mask_text
from common.text import extract_pin
from rules.engine import parse_date

from . import store
from .doctypes import DATE, DOC_TYPES, ID, NUMBER, DocType, generic_doc_type, json_schema, resolve_doc_type

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
log = logging.getLogger("kaagaz.vision")

PROMPT_VERSION = "v2"
RUNTIME_CACHE = ROOT / "data" / "cache" / "extract"
DEMO_CACHE = ROOT / "data" / "documents" / "extractions"
LOW_CONFIDENCE = 0.6

SYSTEM = """You read Indian government documents from photos for a caseworker app that helps
citizens fill applications correctly. In this demo every document is FICTIONAL test data with a
SPECIMEN watermark, and ID numbers are already masked; transcribing them is the expected task.
Rules:
- Copy every value EXACTLY as printed. Do not correct spellings, do not expand initials
  ("K." stays "K."), do not translate, do not guess.
- Latin-script fields get the Latin text printed on the document; Devanagari fields get the
  Devanagari text. If a field is not printed, return an empty string with confidence 0.
- confidence is 0..1: how sure you are that the value is exactly what is printed (blurred,
  cut-off or ambiguous text must get a low confidence).
- Never output a full 12-digit ID number; if one is printed, output only its last 4 digits
  prefixed by "XXXX XXXX ".
- is_specimen: true if the image has a SPECIMEN / DEMO / नमूना watermark.
- Ignore watermark text when reading fields."""

Provider = Callable[[bytes, str, DocType], tuple[dict, str]]


# ---------- providers ----------

def _gemini(model: str) -> Provider:
    def call(data: bytes, mime: str, doc: DocType) -> tuple[dict, str]:
        from google import genai
        from google.genai import types

        key = os.getenv("GEMINI_API_KEY")
        if not key:
            raise RuntimeError("GEMINI_API_KEY not set")
        client = genai.Client(api_key=key)
        resp = client.models.generate_content(
            model=model,
            contents=[types.Part.from_bytes(data=data, mime_type=mime), _user_prompt(doc)],
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM,
                response_mime_type="application/json",
                response_json_schema=json_schema(doc),
                temperature=0, seed=7,
                media_resolution=types.MediaResolution.MEDIA_RESOLUTION_HIGH,
            ),
        )
        return json.loads(resp.text), f"gemini:{model}"
    call.provider_name = f"gemini:{model}"
    return call


def _strict(schema: Any) -> Any:
    """Groq strict json_schema needs additionalProperties: false on every object."""
    if isinstance(schema, dict):
        out = {k: _strict(v) for k, v in schema.items()}
        if out.get("type") == "object":
            out["additionalProperties"] = False
            out["required"] = list(out.get("properties", {}))
        return out
    if isinstance(schema, list):
        return [_strict(v) for v in schema]
    return schema


def _post_with_retry(url: str, headers: dict, json: dict, attempts: int = 3) -> httpx.Response:
    """POST, waiting out 429 rate limits (Groq free tier: tokens per minute) up to ~60 s in total."""
    for i in range(attempts):
        resp = httpx.post(url, headers=headers, json=json, timeout=60)
        if resp.status_code != 429 or i == attempts - 1:
            return resp
        wait = min(float(resp.headers.get("retry-after") or 10), 30)
        log.info("rate limited; retrying in %.0f s", wait)
        time.sleep(wait)
    return resp


def _groq(model: str) -> Provider:
    def call(data: bytes, mime: str, doc: DocType) -> tuple[dict, str]:
        key = os.getenv("GROQ_API_KEY")
        if not key:
            raise RuntimeError("GROQ_API_KEY not set")
        url = f"data:{mime};base64,{base64.b64encode(data).decode()}"
        resp = _post_with_retry(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": model, "temperature": 0,
                  "messages": [{"role": "system", "content": SYSTEM},
                               {"role": "user", "content": [{"type": "text", "text": _user_prompt(doc)},
                                                            {"type": "image_url", "image_url": {"url": url}}]}],
                  "response_format": {"type": "json_schema", "json_schema": {
                      "name": "extraction", "strict": True, "schema": _strict(json_schema(doc))}}},
        )
        resp.raise_for_status()
        return json.loads(resp.json()["choices"][0]["message"]["content"]), f"groq:{model}"
    call.provider_name = f"groq:{model}"
    return call


def groundtruth_replay(data: bytes, mime: str, doc: DocType) -> tuple[dict, str]:
    """TEST / OFFLINE-DEV ONLY: replays data/documents/index.json for the 15 demo images.

    Enabled only with KAAGAZ_VISION_PROVIDERS=groundtruth. It is not vision: results are
    labelled `groundtruth-replay` and never written to the committed demo cache.
    """
    path = store.demo_index().get(store.image_id_for(data))
    if path is None:
        raise RuntimeError("groundtruth replay only knows the demo images")
    index = json.loads((store.DEMO_DOCS / "index.json").read_text(encoding="utf-8"))
    rel = path.relative_to(store.DEMO_DOCS).as_posix()
    truth = next(i for i in index["images"] if i["path"] == rel)
    f = truth["fields"]
    fields = {n: {"value": str(f.get(f"{n}_as_printed", f.get(n, "")) or ""), "confidence": 0.99 if f.get(n) else 0}
              for n in doc.fields}
    raw = {"doc_type_detected": truth["spec_doc_id"], "is_specimen": True, "legibility": "good", "fields": fields}
    if doc.members:
        raw["members"] = [m | {"confidence": 0.99} for m in f.get("members", [])]
    return raw, "groundtruth-replay"


def default_providers() -> list[Provider]:
    if os.getenv("KAAGAZ_VISION_PROVIDERS") == "groundtruth":
        return [groundtruth_replay]
    providers = [_gemini(os.getenv("KAAGAZ_VISION_MODEL") or "gemini-3.8-flash"),
                 _gemini(os.getenv("KAAGAZ_VISION_FALLBACK_MODEL") or "gemini-3.5-flash-lite")]
    if os.getenv("GROQ_API_KEY"):
        providers.append(_groq(os.getenv("KAAGAZ_GROQ_VISION_MODEL") or "qwen/qwen3.8-27b"))
    return providers


def _user_prompt(doc: DocType) -> str:
    lines = [f"Expected document: {doc.title_en} ({doc.title_hi}). {doc.hint}", "Fields:"]
    lines += [f"- {name}: {desc}" for name, (_, desc) in doc.fields.items()]
    if doc.members:
        lines.append("- members: every row of the family member table (name in Latin, name_hi in Devanagari, "
                     "relation in English, age as a number).")
    return "\n".join(lines)


# ---------- post-processing ----------

def _number(v: str) -> int | float | None:
    digits = re.sub(r"[^\d.]", "", v.replace(",", ""))
    if not digits or digits == ".":
        return None
    n = float(digits)
    return int(n) if n.is_integer() else n


def _mask_id(v: str) -> str:
    digits = re.sub(r"\D", "", v)
    if len(digits) >= 4:
        return f"XXXX XXXX {digits[-4:]}" if len(digits) in (4, 12) else "X" * max(len(digits) - 4, 4) + digits[-4:]
    return mask_text(v)


def normalise(raw: dict, doc: DocType) -> dict:
    """Model output -> flat fields (spec names), per-field confidence, masking, derived values."""
    fields: dict[str, Any] = {}
    confidence: dict[str, float] = {}
    notes = [str(n) for n in raw.get("notes") or []]
    for name, (kind, _) in doc.fields.items():
        item = (raw.get("fields") or {}).get(name) or {}
        value = str(item.get("value") or "").strip() if not isinstance(item, str) else item.strip()
        conf = float(item.get("confidence", 0) or 0) if isinstance(item, dict) else 0.5
        if not value:
            continue
        if kind == DATE:
            if re.fullmatch(r"\d{4}", value):
                parsed = value  # year only
            else:
                d = parse_date(value)
                parsed = d.isoformat() if d else value
            if parsed != value:
                fields[f"{name}_as_printed"] = value
            value = parsed
        elif kind == NUMBER:
            num = _number(value)
            if num is None:
                notes.append(f"could not read a number from {name}: {value!r}")
                continue
            value = num
        elif kind == ID:
            value = _mask_id(value)
        if isinstance(value, str):
            value = mask_text(value)
        fields[name], confidence[name] = value, round(max(0.0, min(conf, 1.0)), 2)

    if doc.members:
        members = []
        for m in raw.get("members") or []:
            if not (m.get("name") or m.get("name_hi")):
                continue
            members.append({k: m.get(k) for k in ("name", "name_hi", "relation", "age") if m.get(k) not in (None, "")})
        if members:
            fields["members"] = members
            confidence["members"] = round(min(float(m.get("confidence", 1) or 0) for m in raw["members"]), 2)

    # Derived values (marked in notes so the agent can confirm them).
    if "pin" in doc.fields and "pin" not in fields and (pin := extract_pin(fields.get("address"))):
        fields["pin"], confidence["pin"] = pin, confidence.get("address", 0.5)
    if doc.id == "salary_slip" and "annual_income" not in fields and isinstance(fields.get("gross_monthly"), (int, float)):
        fields["annual_income"] = fields["gross_monthly"] * 12
        confidence["annual_income"] = confidence.get("gross_monthly", 0.5)
        notes.append("annual_income derived as gross_monthly x 12")
    if doc.id in ("salary_slip", "self_declaration"):
        fields["type"] = doc.id

    return {"fields": fields, "confidence": confidence, "notes": notes,
            "missing": [f for f in doc.fields if f not in fields],
            "low_confidence": sorted(f for f, c in confidence.items() if c < LOW_CONFIDENCE)}


MAX_EDGE = 1600  # px; vision models downscale anyway, and a 12 MP phone photo is slow to send
MAX_SEND_BYTES = 1_500_000


def prepare_image(data: bytes, mime: str) -> tuple[bytes, str]:
    """Phone photos -> upright JPEG with the long edge <= MAX_EDGE (small images pass through)."""
    from io import BytesIO

    from PIL import Image, ImageOps

    try:
        img = Image.open(BytesIO(data))
        if max(img.size) <= MAX_EDGE and len(data) <= MAX_SEND_BYTES and mime in ("image/jpeg", "image/png"):
            return data, mime
        img = ImageOps.exif_transpose(img).convert("RGB")  # honour the phone's rotation flag
        img.thumbnail((MAX_EDGE, MAX_EDGE))
        out = BytesIO()
        img.save(out, "JPEG", quality=88)
        return out.getvalue(), "image/jpeg"
    except Exception:  # noqa: BLE001 - unreadable here (e.g. HEIC): let the provider try the original
        return data, mime


# ---------- cache + entry point ----------

def cache_key(data: bytes, doc_id: str) -> str:
    return hashlib.sha256(data + f"|{doc_id}|{PROMPT_VERSION}".encode()).hexdigest()


def _cache_paths(key: str) -> list[Path]:
    return [DEMO_CACHE / f"{key}.json", RUNTIME_CACHE / f"{key}.json"]


def extract_document(image_id: str, doc_type: str, field_names: list[str] | None = None,
                     providers: list[Provider] | None = None, use_cache: bool = True) -> dict:
    """Read one document image. Never raises for model problems: returns {"error": ...} instead."""
    try:
        data, mime = store.load(image_id)
    except KeyError as e:
        return {"image_id": image_id, "error": "unknown_image", "message": str(e)}
    doc = resolve_doc_type(doc_type) or generic_doc_type(doc_type, field_names or ["name", "address", "date"])
    key = cache_key(data, doc.id)
    if providers is None and os.getenv("KAAGAZ_VISION_PROVIDERS") == "groundtruth":
        use_cache = False  # replay must not read real extractions from the cache (tests stay hermetic)

    if use_cache:
        for path in _cache_paths(key):
            if path.exists():
                return json.loads(path.read_text(encoding="utf-8")) | {"cached": True}

    errors = []
    started = time.time()
    # Demo images go to the model as they are (the replay provider identifies them by bytes);
    # phone photos are downscaled first.
    model_input = (data, mime) if image_id in store.demo_index() else prepare_image(data, mime)
    for provider in providers if providers is not None else default_providers():
        name = getattr(provider, "provider_name", None)
        if name and breaker.is_dead(name):
            errors.append(f"{name}: skipped (failed recently with a billing/auth error)")
            continue
        try:
            raw, model = provider(*model_input, doc)
            break
        except Exception as e:  # noqa: BLE001 - any provider failure falls through to the next
            if name:
                breaker.record_failure(name, e)
            errors.append(f"{type(e).__name__}: {str(e)[:200]}")
            log.warning("vision provider failed: %s", errors[-1])
    else:
        return {"image_id": image_id, "doc_type": doc.id, "error": "vision_unavailable", "details": errors,
                "message_hi": "अभी फ़ोटो पढ़ नहीं पा रहे। थोड़ी देर बाद दोबारा भेजिए, या जानकारी बोलकर बताइए।",
                "message_en": "Could not read the photo right now. Please resend it later, or tell me the details."}

    detected = raw.get("doc_type_detected") or "other"
    result = {
        "image_id": image_id, "doc_type": doc.id, "doc_type_detected": detected,
        # None for documents without a template (the model cannot name them).
        "doc_type_matches": detected in (doc.id, *doc.aliases) if doc.id in DOC_TYPES else None,
        "is_specimen": bool(raw.get("is_specimen")), "legibility": raw.get("legibility") or "fair",
        **normalise(raw, doc),
        "model": model, "prompt_version": PROMPT_VERSION, "seconds": round(time.time() - started, 1),
        "fallback_errors": errors,
    }
    if model != "groundtruth-replay":  # a replay is not an extraction: never cache it
        target = DEMO_CACHE if image_id in store.demo_index() else RUNTIME_CACHE
        target.mkdir(parents=True, exist_ok=True)
        (target / f"{key}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result | {"cached": False}
