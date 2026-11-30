"""Pre-render every fixed sentence the demo can speak, so the finale needs (almost) no TTS calls.

Writes MP3s to data/audio/ (committed). The agent serves a cached file whenever a reply's text
matches exactly - greeting, fallbacks, spec questions, document checklists, eligibility messages,
and each persona's precheck fix texts (e.g. Ramesh's affidavit advice).

Usage:  python scripts/precache_demo.py [--dry-run] [--en]
Cost:   Sarvam bulbul:v4-flash is about Rs 20 per 10,000 characters; --dry-run prints the total first.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent import voice  # noqa: E402
from agent.core import ALL_OK, FALLBACK_REPLY, GREETING, NOT_HEARD, checklist_phrase  # noqa: E402
from common.spec import load_specs_dir  # noqa: E402
from rules.engine import COLLECTION_CODES, precheck  # noqa: E402
from rules.services import required_documents  # noqa: E402
from tests.test_personas import answers_for, documents_for  # noqa: E402

RS_PER_CHAR = 20 / 10_000


def demo_texts(lang: str) -> list[str]:
    hi = lang == "hi"
    texts = [GREETING[lang], ALL_OK[lang], NOT_HEARD[lang], FALLBACK_REPLY[lang]]
    specs = load_specs_dir(ROOT / "specs")
    for spec in specs.values():
        texts += [q.ask_hi if hi else q.ask_en for q in spec.questions]
        texts.append(checklist_phrase(required_documents(spec), lang))
        texts += [r.message_hi if hi else r.message_en for r in spec.eligibility]
    personas = json.loads((ROOT / "data" / "personas.json").read_text(encoding="utf-8"))
    today = date.fromisoformat(personas["reference_date"])
    for p in personas["personas"]:
        result = precheck(specs[p["target_service"]], answers_for(p), documents_for(p["id"]), today=today)
        texts += [i["fix_hi" if hi else "fix_en"] for i in result["issues"] if i["code"] not in COLLECTION_CODES]
    return list(dict.fromkeys(t.strip() for t in texts if t and t.strip()))


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="only list what would be rendered")
    parser.add_argument("--en", action="store_true", help="also render the English versions")
    args = parser.parse_args()

    langs = ["hi", "en"] if args.en else ["hi"]
    todo = [(t, lang) for lang in langs for t in demo_texts(lang)
            if not voice.cached_audio(voice.tts_key(t, lang))]
    chars = sum(len(t) for t, _ in todo)
    print(f"{len(todo)} sentences to render, {chars} characters (about Rs {chars * RS_PER_CHAR:.1f})")
    if args.dry_run:
        for t, lang in todo:
            print(f"  [{lang}] {t[:90]}")
        return
    done = 0
    for t, lang in todo:
        try:
            path = await voice.synthesize(t, lang, folder=voice.DEMO_AUDIO)
            done += 1
            print(f"  ok {path.name}  {t[:60]}")
        except voice.VoiceError as e:
            print(f"  FAILED ({e.code}) {t[:60]}: {e.message}")
            if e.code in ("no_key", "credits_exhausted"):
                break
    total = len(list(voice.DEMO_AUDIO.glob("*.mp3")))
    print(f"rendered {done}/{len(todo)}; {total} files in {voice.DEMO_AUDIO}")


if __name__ == "__main__":
    asyncio.run(main())
