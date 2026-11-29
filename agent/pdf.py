"""Filled application PDF (bilingual), drawn with Pillow so Hindi conjuncts render correctly.

reportlab cannot shape Devanagari (र्मा, क्ष would break); Pillow with libraqm can, and
Pillow writes PDFs directly. The page is clearly marked as a Kaagaz draft, not an official form.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from common.masking import mask_text

from . import config

FONT = config.ROOT / "data" / "fonts" / "NotoSansDevanagari.ttf"
W, H, M = 1240, 1754, 80  # A4 at 150 dpi
FOOTER_Y = H - 200


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT), size, layout_engine=ImageFont.Layout.RAQM)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    lines, line = [], ""
    for word in str(text).split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    return lines + ([line] if line else [])


def resolve_form_fields(spec: dict, answers: dict, documents: dict) -> list[dict]:
    """[{label_hi, label_en, value}] from the spec's form_fields (answer:/doc: sources)."""
    rows = []
    for f in spec.get("form_fields", []):
        src = f.get("source", "answer")
        if src == "answer":
            value = answers.get(f["key"])
        elif src.startswith("answer:"):
            value = answers.get(src.split(":", 1)[1])
        elif src.startswith("doc:"):
            doc_id, _, field = src[4:].partition(".")
            doc = documents.get(doc_id) or {}
            if not doc:  # one_of group, e.g. income_proof -> salary_slip / self_declaration
                group = next((d for d in spec.get("required_docs", []) if d["id"] == doc_id), {})
                doc = next((documents[m] for m in group.get("one_of") or [] if m in documents), {})
                if field == "type" and not doc.get("type"):
                    doc = {"type": next((m for m in group.get("one_of") or [] if m in documents), "")}
            value = doc.get(field)
        else:
            value = None
        if value not in (None, ""):
            rows.append({"label_hi": f.get("label_hi", ""), "label_en": f.get("label_en", f["key"]),
                         "value": mask_text(str(value))})
    return rows


def render_application(spec: dict, answers: dict, documents: dict, application: dict | None,
                       precheck: dict | None, out_path: Path) -> Path:
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    title, h1, body, small = _font(40), _font(28), _font(24), _font(19)

    # Watermark
    wm = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(wm).text((150, 800), "KAAGAZ DRAFT — मसौदा", font=_font(90), fill=(200, 60, 60, 40))
    img.paste(wm.rotate(30, center=(W // 2, H // 2)), (0, 0), wm.rotate(30, center=(W // 2, H // 2)))

    y = M
    d.rectangle([0, 0, W, 150], fill=(20, 90, 100))
    d.text((M, 30), f"{spec.get('name_hi', '')}  |  {spec.get('name', '')}", font=title, fill="white")
    d.text((M, 95), "आवेदन का मसौदा — Kaagaz द्वारा तैयार (सरकारी फ़ॉर्म नहीं)  •  Application draft prepared by Kaagaz",
           font=small, fill=(220, 240, 240))
    y = 180
    app_id = (application or {}).get("id", "—")
    d.text((M, y), f"आवेदन संख्या / Application no.: {app_id}", font=h1, fill="black")
    y += 44
    d.text((M, y), f"दिनांक / Date: {date.today().isoformat()}    प्राधिकारी / Authority: {spec.get('authority', '')}",
           font=body, fill=(60, 60, 60))
    y += 60

    for row in resolve_form_fields(spec, answers, documents):
        label = f"{row['label_hi']} / {row['label_en']}"
        d.text((M, y), label, font=small, fill=(90, 90, 90))
        y += 28
        for line in _wrap(d, row["value"], body, W - 2 * M):
            d.text((M + 20, y), line, font=body, fill="black")
            y += 34
        y += 10
        if y > H - 520:
            break

    y += 10
    d.line([M, y, W - M, y], fill=(180, 180, 180), width=2)
    y += 20
    d.text((M, y), "संलग्न दस्तावेज़ / Documents attached", font=h1, fill="black")
    y += 44
    names = {doc["id"]: doc for doc in spec.get("required_docs", [])}
    for doc_id in documents:
        doc = names.get(doc_id, {})
        d.text((M + 20, y), f"• {doc.get('name_hi', doc_id)} / {doc.get('name_en', doc_id)}", font=body, fill="black")
        y += 34

    if precheck:
        y += 16
        warn = [i for i in precheck.get("issues", []) if i["severity"] == "warning" and i.get("fix_hi")]
        status = ("पूर्व-जाँच: कोई रोकने वाली समस्या नहीं" if precheck.get("ok") else "पूर्व-जाँच: समस्याएँ बाकी हैं")
        d.text((M, y), f"{status} / Pre-check: {precheck.get('errors', 0)} errors, {len(warn)} warnings",
               font=body, fill=(20, 110, 60) if precheck.get("ok") else (170, 40, 40))
        y += 40
        for issue in warn[:3]:
            for line in _wrap(d, "• " + issue["fix_hi"], small, W - 2 * M - 20):
                if y > FOOTER_Y - 40:  # never run into the footer
                    break
                d.text((M + 20, y), line, font=small, fill=(120, 80, 0))
                y += 26

    y = FOOTER_Y
    d.line([M, y, W - M, y], fill=(180, 180, 180), width=2)
    fee = spec.get("fee_inr")
    fee = int(fee) if isinstance(fee, float) and fee.is_integer() else fee
    sla = spec.get("sla_days")
    d.text((M, y + 20), f"फ़ीस / Fee: ₹{fee if fee is not None else '—'}    समय सीमा / Time limit: {sla or '—'} दिन / days",
           font=body, fill="black")
    d.text((M, y + 70), "यह Kaagaz हैकाथॉन डेमो का मसौदा है; जमा करने से पहले आधिकारिक पोर्टल/तहसील पर जाँच लें।",
           font=small, fill=(110, 110, 110))
    d.text((M, y + 100), "Draft from the Kaagaz hackathon demo; verify on the official portal / at the Tehsil before submitting.",
           font=small, fill=(110, 110, 110))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "PDF", resolution=150.0)
    return out_path
