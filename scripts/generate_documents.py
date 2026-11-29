"""Generate FICTIONAL bilingual (Hindi + English) mock documents for the Kaagaz demo.

Every image carries a diagonal SPECIMEN watermark and a "fictional data" footer.
No government emblems, logos, QR codes or real ID numbers are used.

Usage:  python scripts/generate_documents.py
Reads data/personas.json, writes data/documents/<persona_id>/*.png and data/documents/index.json.
Needs Pillow built with libraqm (PIL.features.check('raqm')) so Devanagari conjuncts shape correctly.
"""

from __future__ import annotations

import json
import math
import random
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, features

HERE = Path(__file__).resolve().parent.parent / "data"
FONT = HERE / "fonts" / "NotoSansDevanagari.ttf"
OUT = HERE / "documents"
FOOTER = "Fictional data generated for Kaagaz hackathon demo  •  काल्पनिक डेटा — असली दस्तावेज़ नहीं"
WM_EN = "SPECIMEN — FOR DEMO ONLY"
WM_HI = "नमूना — केवल डेमो हेतु"

assert features.check("raqm"), "Pillow needs libraqm for correct Devanagari shaping"

INK = (25, 25, 35)
MUTED = (90, 95, 110)


@lru_cache(maxsize=None)
def font(size: int, weight: str = "Regular") -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(FONT), size, layout_engine=ImageFont.Layout.RAQM)
    f.set_variation_by_name(weight)
    return f


def text(d: ImageDraw.ImageDraw, xy, s, size=26, weight="Regular", fill=INK, anchor="la"):
    d.text(xy, s, font=font(size, weight), fill=fill, anchor=anchor)


def tw(s, size=26, weight="Regular") -> int:
    return int(font(size, weight).getlength(s))


def wrap(s: str, size: int, maxw: int, weight="Regular") -> list[str]:
    words, lines, cur = s.split(" "), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if tw(trial, size, weight) <= maxw or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def para(d, x, y, s, size, maxw, weight="Regular", fill=INK, gap=1.55) -> int:
    for line in wrap(s, size, maxw, weight):
        text(d, (x, y), line, size, weight, fill)
        y += int(size * gap)
    return y


def watermark(img: Image.Image) -> Image.Image:
    w, h = img.size
    diag = int(math.hypot(w, h))
    layer = Image.new("RGBA", (diag, diag), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    size = max(40, int(w / 13))
    color = (200, 20, 20, 62)
    # repeat the two-line mark down the page so every region is covered
    step = int(size * 4.2)
    for i, cy in enumerate(range(diag // 2 - step * 3, diag // 2 + step * 3 + 1, step)):
        ld.text((diag // 2, cy), WM_EN, font=font(size, "Bold"), fill=color, anchor="mm")
        ld.text((diag // 2, cy + int(size * 1.3)), WM_HI, font=font(size, "Bold"), fill=color, anchor="mm")
    layer = layer.rotate(math.degrees(math.atan2(h, w)), resample=Image.BICUBIC)
    box = ((diag - w) // 2, (diag - h) // 2)
    crop = layer.crop((box[0], box[1], box[0] + w, box[1] + h))
    base = img.convert("RGBA")
    base.alpha_composite(crop)
    return base.convert("RGB")


def footer(img: Image.Image) -> None:
    w, h = img.size
    d = ImageDraw.Draw(img)
    d.rectangle([0, h - 44, w, h], fill=(255, 236, 200))
    d.line([0, h - 44, w, h - 44], fill=(210, 150, 60), width=2)
    sz = 20 if w > 1100 else 17
    text(d, (w // 2, h - 22), FOOTER, sz, "Medium", (120, 60, 0), anchor="mm")


def finish(img: Image.Image) -> Image.Image:
    footer(img)
    return watermark(img)


def silhouette(img: Image.Image, box) -> None:
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = box
    d.rectangle(box, fill=(222, 226, 232), outline=(150, 155, 165), width=2)
    cx, w, h = (x0 + x1) // 2, x1 - x0, y1 - y0
    r = int(w * 0.2)
    d.ellipse([cx - r, y0 + int(h * 0.18), cx + r, y0 + int(h * 0.18) + 2 * r], fill=(160, 166, 178))
    d.pieslice([x0 + int(w * 0.1), y0 + int(h * 0.58), x1 - int(w * 0.1), y1 + int(h * 0.35)], 180, 360, fill=(160, 166, 178))
    text(d, (cx, y1 - 18), "PHOTO / फ़ोटो", 16, "Medium", (100, 105, 115), anchor="mm")


def signature(d: ImageDraw.ImageDraw, x, y, w=220, seed=1, color=(30, 50, 140)) -> None:
    rnd = random.Random(seed)
    pts, px = [], x
    for i in range(28):
        px += w / 28
        pts.append((px, y + math.sin(i * 0.9 + seed) * 14 + rnd.uniform(-6, 6)))
    d.line(pts, fill=color, width=3, joint="curve")
    d.line([(x + 10, y + 24), (x + w * 0.8, y + 18)], fill=color, width=2)


def demo_stamp(d, cx, cy, r, line1, line2, color=(120, 40, 160)):
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=color, width=4)
    d.ellipse([cx - r + 10, cy - r + 10, cx + r - 10, cy + r - 10], outline=color, width=2)
    text(d, (cx, cy - 14), line1, 20, "Bold", color, anchor="mm")
    text(d, (cx, cy + 16), line2, 18, "Medium", color, anchor="mm")


def fmt_date(iso: str) -> str:
    y, m, dd = iso.split("-")
    return f"{dd}/{m}/{y}"


def inr(n: int) -> str:
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts) + "," + tail


def addr_en(a: dict) -> str:
    return f"{a['house_en']}, {a['village_en']}, {a['tehsil_en']}, {a['district_en']}, {a['state_en']} - {a['pin']}"


def addr_hi(a: dict) -> str:
    return f"{a['house_hi']}, {a['village_hi']}, {a['tehsil_hi']}, {a['district_hi']}, {a['state_hi']} - {a['pin']}"


GENDER_EN = {"M": "Male", "F": "Female"}

# ---------------------------------------------------------------- documents


def id_card(p: dict) -> tuple[Image.Image, dict]:
    W, H = 1300, 820
    img = Image.new("RGB", (W, H), (250, 251, 247))
    d = ImageDraw.Draw(img)
    # header band (neutral teal; deliberately not the national ID look)
    d.rectangle([0, 0, W, 120], fill=(20, 110, 120))
    text(d, (40, 26), "पहचान पत्र (डेमो)", 40, "Bold", (255, 255, 255))
    text(d, (W - 40, 32), "Identity Card (Demo)", 36, "Bold", (255, 255, 255), anchor="ra")
    text(d, (40, 82), "Kaagaz Demo Registry — not issued by any government", 18, "Regular", (200, 235, 238))
    d.rounded_rectangle([12, 12, W - 12, H - 56], radius=24, outline=(20, 110, 120), width=4)

    silhouette(img, (50, 160, 320, 490))
    x, y = 370, 160
    rows = [
        ("नाम / Name", p["name_hi"], p["name_en"]),
        (p["relation_hi"].split(":")[0] + " / " + p["relation_en"].split(":")[0], p["relation_hi"].split(": ")[1], p["relation_en"].split(": ")[1]),
        ("जन्म तिथि / DOB", fmt_date(p["dob"]), None),
        ("लिंग / Gender", f"{p['gender_hi']} / {GENDER_EN[p['gender']]}", None),
    ]
    for label, v1, v2 in rows:
        text(d, (x, y), label, 20, "Medium", MUTED)
        y += 30
        text(d, (x, y), v1, 32, "Bold")
        if v2:
            text(d, (x + tw(v1, 32, "Bold") + 24, y + 4), v2, 28, "SemiBold")
        y += 56
    text(d, (x, y), "पता / Address", 20, "Medium", MUTED)
    y += 30
    y = para(d, x, y, addr_hi(p["address"]), 23, W - x - 50, "Medium", gap=1.45)
    y = para(d, x, y + 2, addr_en(p["address"]), 21, W - x - 50, "Regular", gap=1.4)

    d.line([50, 640, W - 50, 640], fill=(20, 110, 120), width=2)
    text(d, (50, 662), "संख्या / No.", 20, "Medium", MUTED)
    text(d, (220, 652), p["id_card_no"], 44, "Bold")
    bx = 220 + tw(p["id_card_no"], 44, "Bold") + 30
    d.rounded_rectangle([bx, 652, bx + 190, 706], radius=8, fill=(200, 20, 20))
    text(d, (bx + 95, 679), "SPECIMEN", 28, "Bold", (255, 255, 255), anchor="mm")
    text(d, (50, 724), "Masked demo number — not a real identity number.", 18, "Regular", MUTED)

    gt = {
        "name": p["name_en"], "name_hi": p["name_hi"], "dob": p["dob"], "dob_as_printed": fmt_date(p["dob"]),
        "gender": GENDER_EN[p["gender"]], "relation": p["relation_en"], "relation_hi": p["relation_hi"],
        "address": addr_en(p["address"]), "address_hi": addr_hi(p["address"]),
        "state": p["address"]["state_en"], "pin": p["address"]["pin"], "id_number": p["id_card_no"],
    }
    return finish(img), gt


def ration_card(p: dict) -> tuple[Image.Image, dict]:
    a = p.get("old_address") or p["address"]  # p3: ration card still has the old village address
    head_hi = p.get("name_on_ration_card_hi", p["name_hi"])
    head_en = p.get("name_on_ration_card_en", p["name_en"])
    W, H = 1400, 1060
    img = Image.new("RGB", (W, H), (252, 248, 236))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 130], fill=(150, 70, 30))
    text(d, (40, 22), "राशन कार्ड (डेमो)", 44, "Bold", (255, 255, 255))
    text(d, (W - 40, 30), "Ration Card (Demo)", 38, "Bold", (255, 255, 255), anchor="ra")
    text(d, (40, 86), "Demo Supply Office — fictional card for software testing", 20, "Regular", (250, 225, 205))
    d.rectangle([14, 14, W - 14, H - 58], outline=(150, 70, 30), width=4)

    y = 160
    text(d, (50, y), "कार्ड संख्या / Card No.:", 24, "Medium", MUTED)
    text(d, (340, y - 4), p["ration_card_no"], 30, "Bold")
    text(d, (760, y), "श्रेणी / Type:", 24, "Medium", MUTED)
    text(d, (920, y - 4), f"{p['ration_card_type']} (पात्र गृहस्थी)", 30, "Bold")
    y += 64
    text(d, (50, y), "परिवार के मुखिया / Head of Family:", 24, "Medium", MUTED)
    text(d, (470, y - 6), f"{head_hi}  /  {head_en}", 34, "Bold")
    y += 64
    text(d, (50, y), "पता / Address:", 24, "Medium", MUTED)
    y2 = para(d, 230, y - 2, addr_hi(a), 26, W - 290, "SemiBold", gap=1.45)
    y = para(d, 230, y2, addr_en(a), 23, W - 290, "Regular", gap=1.4) + 20

    # members table
    cols = [(50, "क्र. / S.No."), (210, "सदस्य का नाम / Member Name"), (830, "संबंध / Relation"), (1140, "आयु / Age")]
    d.rectangle([40, y, W - 40, y + 54], fill=(240, 220, 190))
    for cx, lab in cols:
        text(d, (cx, y + 13), lab, 22, "Bold")
    y += 54
    for i, m in enumerate(p["family"], 1):
        if i % 2 == 0:
            d.rectangle([40, y, W - 40, y + 64], fill=(248, 240, 222))
        text(d, (70, y + 16), str(i), 24)
        text(d, (210, y + 4), m["name_hi"], 26, "SemiBold")
        text(d, (210, y + 36), m["name_en"], 19, "Regular", MUTED)
        text(d, (830, y + 4), m["relation_hi"], 24)
        text(d, (830, y + 36), m["relation_en"], 19, "Regular", MUTED)
        text(d, (1160, y + 16), str(m["age"]), 24)
        y += 64
    d.rectangle([40, y - 64 * len(p["family"]) - 54, W - 40, y], outline=(150, 70, 30), width=2)
    signature(d, W - 380, H - 170, seed=7, color=(60, 60, 60))
    text(d, (W - 270, H - 112), "जारीकर्ता (डेमो) / Issuer (Demo)", 20, "Medium", MUTED, anchor="ma")

    gt = {
        "card_number": p["ration_card_no"], "card_type": p["ration_card_type"],
        "head_name": head_en, "head_name_hi": head_hi,
        "members": [{"name": m["name_en"], "name_hi": m["name_hi"], "relation": m["relation_en"], "age": m["age"]} for m in p["family"]],
        "address": addr_en(a), "address_hi": addr_hi(a), "state": a["state_en"], "pin": a["pin"],
    }
    return finish(img), gt


MONTHS_HI = {"03": "मार्च", "10": "अक्टूबर"}
MONTHS_EN = {"03": "March", "10": "October"}


def salary_slip(p: dict) -> tuple[Image.Image, dict]:
    ip = p["income_proof"]
    gross = ip["monthly_gross_inr"]
    if gross == 11500:
        earn = [("मूल वेतन / Basic", 8000), ("मकान किराया भत्ता / HRA", 2000), ("वाहन भत्ता / Conveyance", 1500)]
    else:
        earn = [("मूल वेतन / Basic", 6500), ("मकान किराया भत्ता / HRA", 1500), ("अन्य भत्ता / Other", 1000)]
    basic = earn[0][1]
    ded = [("भविष्य निधि / PF (12%)", round(basic * 0.12)), ("ईएसआई / ESI (0.75%)", math.ceil(gross * 0.0075))]
    net = gross - sum(v for _, v in ded)
    yy, mm = ip["pay_month"].split("-")
    month = f"{MONTHS_HI[mm]} {yy} / {MONTHS_EN[mm]} {yy}"

    W, H = 1240, 1100
    img = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 140], fill=(40, 60, 110))
    text(d, (40, 24), p["employer_hi"], 36, "Bold", (255, 255, 255))
    text(d, (40, 80), p["employer_en"] + " • " + p["address"]["district_en"].replace("District ", "") + ", Uttar Pradesh", 22, "Regular", (210, 220, 245))
    y = 170
    text(d, (W // 2, y), "वेतन पर्ची / Salary Slip", 36, "Bold", anchor="ma")
    text(d, (W // 2, y + 52), month, 26, "Medium", MUTED, anchor="ma")
    y += 120
    info = [
        ("कर्मचारी का नाम / Employee Name", f"{p['name_hi']} / {p['name_en']}"),
        ("कर्मचारी कोड / Emp. Code", f"DEMO-EMP-{p['id'][1]}0{p['id'][1]}"),
        ("पद / Designation", f"{p['slip_designation_hi']} / {p['slip_designation_en']}"),
        ("वेतन अवधि / Pay Period", f"01/{mm}/{yy} – {fmt_date(ip['date'])}"),
    ]
    for lab, v in info:
        text(d, (50, y), lab, 22, "Medium", MUTED)
        text(d, (470, y - 3), v, 26, "SemiBold")
        y += 48
    y += 20
    # earnings / deductions
    d.rectangle([40, y, W - 40, y + 50], fill=(225, 232, 248))
    text(d, (60, y + 12), "आय / Earnings", 22, "Bold")
    text(d, (560, y + 12), "₹", 22, "Bold", anchor="ra")
    text(d, (640, y + 12), "कटौती / Deductions", 22, "Bold")
    text(d, (W - 60, y + 12), "₹", 22, "Bold", anchor="ra")
    y += 62
    for i in range(max(len(earn), len(ded))):
        if i < len(earn):
            text(d, (60, y), earn[i][0], 22)
            text(d, (560, y), inr(earn[i][1]), 24, "Medium", anchor="ra")
        if i < len(ded):
            text(d, (640, y), ded[i][0], 22)
            text(d, (W - 60, y), inr(ded[i][1]), 24, "Medium", anchor="ra")
        y += 46
    d.line([40, y, W - 40, y], fill=(40, 60, 110), width=2)
    y += 14
    text(d, (60, y), "कुल आय / Gross", 24, "Bold")
    text(d, (560, y), inr(gross), 26, "Bold", anchor="ra")
    text(d, (640, y), "कुल कटौती / Total Ded.", 24, "Bold")
    text(d, (W - 60, y), inr(gross - net), 26, "Bold", anchor="ra")
    y += 70
    d.rounded_rectangle([40, y, W - 40, y + 70], radius=10, fill=(235, 245, 235), outline=(60, 130, 60), width=2)
    text(d, (60, y + 18), "शुद्ध वेतन / Net Pay", 28, "Bold")
    text(d, (W - 60, y + 16), f"₹ {inr(net)}", 32, "Bold", (30, 100, 30), anchor="ra")
    y += 110
    text(d, (50, y), f"जारी करने की तिथि / Date of issue: {fmt_date(ip['date'])}", 22, "Medium", MUTED)
    demo_stamp(d, 620, H - 150, 70, "DEMO", "COMPANY", (40, 60, 140))
    signature(d, W - 400, H - 180, seed=3)
    text(d, (W - 290, H - 120), "अधिकृत हस्ताक्षर (डेमो) / Authorised Signatory (Demo)", 18, "Medium", MUTED, anchor="ma")

    gt = {
        "type": "salary_slip", "name": p["name_en"], "name_hi": p["name_hi"], "employer": p["employer_en"],
        "designation": p["slip_designation_en"], "pay_month": ip["pay_month"], "date": ip["date"], "gross_monthly": gross, "net_monthly": net,
        "annual_income": gross * 12,
    }
    return finish(img), gt


NUM_WORDS = {72000: ("बहत्तर हज़ार रुपये मात्र", "Rupees Seventy-Two Thousand only"),
             48000: ("अड़तालीस हज़ार रुपये मात्र", "Rupees Forty-Eight Thousand only")}
SRC_HI = {"agriculture": "खेती", "labour": "मज़दूरी", "tailoring": "सिलाई का काम"}
SRC_EN = {"agriculture": "Agriculture", "labour": "Labour", "tailoring": "Tailoring"}


def self_declaration(p: dict) -> tuple[Image.Image, dict]:
    ip = p["income_proof"]
    amt = ip["annual_income_inr"]
    female = p["gender"] == "F"
    W, H = 1240, 1200
    img = Image.new("RGB", (W, H), (253, 252, 245))
    d = ImageDraw.Draw(img)
    d.rectangle([30, 30, W - 30, H - 70], outline=(80, 80, 80), width=3)
    y = 80
    text(d, (W // 2, y), "आय का स्व-घोषणा पत्र", 44, "Bold", anchor="ma")
    text(d, (W // 2, y + 64), "Self-Declaration of Income (Demo)", 30, "SemiBold", MUTED, anchor="ma")
    y += 150
    rel = "पत्नी" if female else "पुत्र"
    karta = "करती" if female else "करता"
    body_hi = (f"मैं, {p['name_hi']}, {rel} {p['father_or_husband_name_hi']}, निवासी {addr_hi(p['address'])}, "
               f"यह घोषणा {karta} हूँ कि मेरे परिवार की सभी स्रोतों से कुल वार्षिक आय ₹{inr(amt)}/- "
               f"({NUM_WORDS[amt][0]}) है। ऊपर दी गई जानकारी मेरी जानकारी में सही है। "
               f"गलत पाए जाने पर मैं कानूनी कार्यवाही के लिए ज़िम्मेदार रहूँगी।" if female else
               f"मैं, {p['name_hi']}, {rel} {p['father_or_husband_name_hi']}, निवासी {addr_hi(p['address'])}, "
               f"यह घोषणा {karta} हूँ कि मेरे परिवार की सभी स्रोतों से कुल वार्षिक आय ₹{inr(amt)}/- "
               f"({NUM_WORDS[amt][0]}) है। ऊपर दी गई जानकारी मेरी जानकारी में सही है। "
               f"गलत पाए जाने पर मैं कानूनी कार्यवाही के लिए ज़िम्मेदार रहूँगा।")
    y = para(d, 80, y, body_hi, 30, W - 160, gap=1.7) + 30

    d.rectangle([80, y, W - 80, y + 54], fill=(235, 235, 225))
    text(d, (100, y + 12), "आय का स्रोत / Source of income", 24, "Bold")
    text(d, (W - 100, y + 12), "वार्षिक आय / Annual (₹)", 24, "Bold", anchor="ra")
    y += 64
    for k, v in p["income_breakdown"].items():
        text(d, (100, y), f"{SRC_HI[k]} / {SRC_EN[k]}", 26)
        text(d, (W - 100, y), inr(v), 26, "Medium", anchor="ra")
        y += 50
    d.line([80, y, W - 80, y], fill=(80, 80, 80), width=2)
    y += 12
    text(d, (100, y), "कुल / Total", 28, "Bold")
    text(d, (W - 100, y), inr(amt), 28, "Bold", anchor="ra")
    y += 80
    he = "wife" if female else "son"
    body_en = (f"I, {p['name_en']}, {he} of {p['father_or_husband_name_en']}, resident of {addr_en(p['address'])}, "
               f"declare that the total annual income of my family from all sources is Rs. {inr(amt)}/- "
               f"({NUM_WORDS[amt][1]}).")
    y = para(d, 80, y, body_en, 24, W - 160, fill=MUTED, gap=1.6) + 50

    place = p["address"]["tehsil_hi"].replace("तहसील ", "")
    text(d, (80, y), f"स्थान / Place: {place}", 26, "Medium")
    text(d, (80, y + 50), f"दिनांक / Date: {fmt_date(ip['date'])}", 26, "Medium")
    signature(d, W - 430, y + 20, seed=11 + len(p["name_en"]))
    text(d, (W - 320, y + 80), "घोषणाकर्ता के हस्ताक्षर", 22, "Medium", MUTED, anchor="ma")
    text(d, (W - 320, y + 112), f"Signature: {p['name_en']}", 20, "Regular", MUTED, anchor="ma")

    gt = {
        "type": "self_declaration", "name": p["name_en"], "name_hi": p["name_hi"],
        "relation": f"{'Wife' if female else 'Son'} of {p['father_or_husband_name_en']}",
        "address": addr_en(p["address"]), "address_hi": addr_hi(p["address"]),
        "annual_income": amt, "income_sources": dict(p["income_breakdown"]),
        "date": ip["date"], "place": p["address"]["tehsil_en"].replace("Tehsil ", ""),
    }
    return finish(img), gt


def death_certificate(p: dict) -> tuple[Image.Image, dict]:
    a = p["address"]
    W, H = 1240, 1500
    img = Image.new("RGB", (W, H), (250, 250, 252))
    d = ImageDraw.Draw(img)
    d.rectangle([24, 24, W - 24, H - 66], outline=(60, 60, 90), width=3)
    d.rectangle([36, 36, W - 36, H - 78], outline=(60, 60, 90), width=1)
    y = 80
    text(d, (W // 2, y), "मृत्यु प्रमाण पत्र (डेमो)", 46, "Bold", anchor="ma")
    text(d, (W // 2, y + 66), "Death Certificate (Demo)", 32, "SemiBold", MUTED, anchor="ma")
    text(d, (W // 2, y + 116), "Demo Registrar, Gram Panchayat Saraiya Malik (fictional office)", 20, "Regular", MUTED, anchor="ma")
    y += 190
    reg = "DEMO-DR-2025-0004"
    rows = [
        ("पंजीकरण संख्या / Registration No.", reg),
        ("मृतक का नाम / Name of deceased", f"{p['husband_name_hi']} / {p['husband_name_en']}"),
        ("लिंग / Sex", "पुरुष / Male"),
        ("मृत्यु की तिथि / Date of death", fmt_date(p["husband_date_of_death"])),
        ("मृत्यु का स्थान / Place of death", f"{a['village_hi'].replace('ग्राम ', '')}, {a['tehsil_hi'].replace('तहसील ', '')}, {a['district_hi'].replace('जिला ', '')}"),
        ("पत्नी का नाम / Name of wife", f"{p['name_hi']} / {p['name_en']}"),
        ("स्थायी पता / Permanent address", addr_hi(a)),
        ("पंजीकरण तिथि / Date of registration", "30/08/2025"),
        ("जारी करने की तिथि / Date of issue", "10/09/2025"),
    ]
    for lab, v in rows:
        text(d, (80, y), lab, 23, "Medium", MUTED)
        y = para(d, 80, y + 36, v, 30, W - 160, "SemiBold", gap=1.45) + 22
        d.line([80, y - 10, W - 80, y - 10], fill=(220, 220, 230), width=1)
    demo_stamp(d, 260, H - 230, 90, "DEMO", "REGISTRAR", (90, 40, 140))
    signature(d, W - 420, H - 240, seed=21, color=(40, 40, 40))
    text(d, (W - 310, H - 180), "रजिस्ट्रार (डेमो) / Registrar (Demo)", 20, "Medium", MUTED, anchor="ma")

    gt = {
        "deceased_name": p["husband_name_en"], "deceased_name_hi": p["husband_name_hi"], "sex": "Male",
        "date_of_death": p["husband_date_of_death"], "place_of_death": f"{a['village_en'].replace('Village ', '')}, {a['tehsil_en'].replace('Tehsil ', '')}, {a['district_en'].replace('District ', '')}",
        "spouse_name": p["name_en"], "spouse_name_hi": p["name_hi"], "registration_number": reg,
        "registration_date": "2025-08-30", "issue_date": "2025-09-10", "address": addr_en(a),
    }
    return finish(img), gt


# ---------------------------------------------------------------- phone photo


def _perspective_coeffs(dst, src):
    import numpy as np
    A, B = [], []
    for (x, y), (u, v) in zip(dst, src):
        A.append([x, y, 1, 0, 0, 0, -u * x, -u * y]); B.append(u)
        A.append([0, 0, 0, x, y, 1, -v * x, -v * y]); B.append(v)
    return np.linalg.solve(np.array(A, float), np.array(B, float)).tolist()


def phone_photo(doc: Image.Image, seed=5) -> Image.Image:
    import numpy as np
    rnd = random.Random(seed)
    w, h = doc.size
    BW, BH = int(w * 1.35), int(h * 1.4)
    # wooden-table-ish background
    yy = np.linspace(0, 1, BH)[:, None]
    xx = np.linspace(0, 1, BW)[None, :]
    grain = 0.5 + 0.5 * np.sin(xx * 90 + np.sin(yy * 7) * 3)
    base = np.stack([120 + 40 * grain, 82 + 25 * grain, 50 + 15 * grain], -1)
    base += np.random.default_rng(seed).normal(0, 6, base.shape)
    bg = Image.fromarray(np.clip(base, 0, 255).astype("uint8"))
    # destination quad (slightly rotated, keystoned)
    ox, oy = (BW - w) // 2, (BH - h) // 2
    j = lambda s: rnd.uniform(-s, s)
    dst = [(ox + 40 + j(20), oy + 70 + j(15)), (ox + w - 10 + j(20), oy + 10 + j(15)),
           (ox + w + 30 + j(20), oy + h - 40 + j(15)), (ox - 20 + j(20), oy + h + 20 + j(15))]
    src = [(0, 0), (w, 0), (w, h), (0, h)]
    coeffs = _perspective_coeffs(dst, src)
    warped = doc.convert("RGBA").transform((BW, BH), Image.PERSPECTIVE, coeffs, Image.BICUBIC)
    # soft shadow
    mask = warped.split()[3]
    shadow = Image.new("RGBA", (BW, BH), (0, 0, 0, 0))
    shadow.paste((0, 0, 0, 110), (14, 18), mask)
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    out = bg.convert("RGBA")
    out.alpha_composite(shadow)
    out.alpha_composite(warped)
    out = out.convert("RGB")
    # uneven lighting + blur + noise + jpeg round-trip
    arr = np.asarray(out).astype(float)
    light = 0.78 + 0.32 * (1 - np.hypot(xx - 0.35, yy - 0.3))
    arr *= np.clip(light, 0.6, 1.1)[..., None]
    arr += np.random.default_rng(seed + 1).normal(0, 4, arr.shape)
    out = Image.fromarray(np.clip(arr, 0, 255).astype("uint8")).filter(ImageFilter.GaussianBlur(1.3))
    out = out.resize((int(BW * 0.75), int(BH * 0.75)), Image.LANCZOS)
    import io
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=55)
    buf.seek(0)
    return Image.open(buf).convert("RGB")


# ---------------------------------------------------------------- main

BUILDERS = {
    "id_card": ("aadhaar", id_card),
    "ration_card": ("ration_card", ration_card),
    "salary_slip": ("salary_slip", salary_slip),
    "self_declaration": ("self_declaration", self_declaration),
    "death_certificate": ("death_certificate", death_certificate),
}
PHONE_VARIANTS = {("p2_name_mismatch", "ration_card"), ("p1_happy", "id_card")}


def main() -> None:
    personas = json.loads((HERE / "personas.json").read_text(encoding="utf-8"))["personas"]
    index = {"_note": "Ground truth for evaluating vision extraction. All data is FICTIONAL. "
                      "'spec_doc_id' is the doc id used in specs/*.yaml (the generic Identity Card stands in for 'aadhaar').",
             "images": []}
    for p in personas:
        pdir = OUT / p["id"]
        pdir.mkdir(parents=True, exist_ok=True)
        for kind in p["documents"]:
            if kind.endswith("_phone_photo"):
                continue
            spec_id, fn = BUILDERS[kind]
            img, gt = fn(p)
            rel = f"{p['id']}/{kind}.png"
            img.save(OUT / rel, optimize=True)
            index["images"].append({"path": rel, "persona_id": p["id"], "doc_kind": kind, "spec_doc_id": spec_id,
                                    "variant": "clean", "size": list(img.size), "fields": gt})
            if (p["id"], kind) in PHONE_VARIANTS:
                ph = phone_photo(img, seed=len(p["id"]))
                prel = f"{p['id']}/{kind}_phone_photo.png"
                ph.save(OUT / prel, optimize=True)
                index["images"].append({"path": prel, "persona_id": p["id"], "doc_kind": kind, "spec_doc_id": spec_id,
                                        "variant": "phone_photo", "size": list(ph.size),
                                        "distortions": ["perspective", "rotation", "shadow", "uneven_light", "gaussian_blur_1.3", "noise", "jpeg_q55", "downscale_0.75"],
                                        "fields": gt})
    (OUT / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {len(index['images'])} images")


if __name__ == "__main__":
    main()
