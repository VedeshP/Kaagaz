"""Document types the vision layer can read, and the fields it extracts for each.

Field names are the ones the rule specs use (`specs/*.yaml`), so an extraction can be passed
straight to `<service>__precheck` as `documents.<doc_id>`.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Field kinds drive post-processing: dates are normalised to YYYY-MM-DD, numbers parsed.
DATE, NUMBER, TEXT, ID = "date", "number", "text", "id"


@dataclass(frozen=True)
class DocType:
    id: str
    title_en: str
    title_hi: str
    hint: str
    fields: dict[str, tuple[str, str]]  # name -> (kind, description for the model)
    members: bool = False  # ration card: list of family members
    aliases: tuple[str, ...] = field(default_factory=tuple)


_NAME = (TEXT, "Person's name in LATIN script exactly as printed (keep initials like 'K.', do not expand)")
_NAME_HI = (TEXT, "Same name in DEVANAGARI exactly as printed, if printed")
_ADDR = (TEXT, "Full address in LATIN script exactly as printed, including PIN")
_ADDR_HI = (TEXT, "Full address in DEVANAGARI exactly as printed, if printed")
_PIN = (TEXT, "6-digit PIN code in the address")

DOC_TYPES: dict[str, DocType] = {d.id: d for d in [
    DocType("aadhaar", "Identity card", "पहचान पत्र",
            "A fictional demo identity card (watermarked SPECIMEN) with name, father/husband, DOB, gender, address and a masked number.", {
                "name": _NAME, "name_hi": _NAME_HI,
                "dob": (DATE, "Date of birth exactly as printed (DD/MM/YYYY or only the year)"),
                "gender": (TEXT, "Gender in English: Male / Female / Transgender"),
                "relation": (TEXT, "Father/Husband line in Latin, e.g. 'Father: Shivprasad Verma'"),
                "relation_hi": (TEXT, "Father/Husband line in Devanagari, if printed"),
                "address": _ADDR, "address_hi": _ADDR_HI, "pin": _PIN,
                "state": (TEXT, "State name in English"),
                "id_number": (ID, "ID number exactly as printed (it is usually masked like XXXX XXXX 1234)"),
            }, aliases=("id_card", "identity_card")),
    DocType("ration_card", "Ration card", "राशन कार्ड",
            "A household ration card with a head of family and a member table.", {
                "card_number": (TEXT, "Ration card number"),
                "card_type": (TEXT, "Card category code only, e.g. PHH, AAY, NPHH"),
                "head_name": (TEXT, "Head of family's name in LATIN exactly as printed (keep initials like 'K.')"),
                "head_name_hi": (TEXT, "Head of family's name in DEVANAGARI exactly as printed"),
                "address": _ADDR, "address_hi": _ADDR_HI, "pin": _PIN,
                "state": (TEXT, "State name in English"),
            }, members=True),
    DocType("salary_slip", "Salary slip", "वेतन पर्ची", "A monthly salary / pay slip.", {
        "name": (TEXT, "Employee name in LATIN exactly as printed"), "name_hi": _NAME_HI,
        "employer": (TEXT, "Employer / company name"), "designation": (TEXT, "Designation in English"),
        "pay_month": (TEXT, "Pay month as YYYY-MM"),
        "date": (DATE, "Date of issue exactly as printed"),
        "gross_monthly": (NUMBER, "Gross monthly earnings in rupees (digits only)"),
        "net_monthly": (NUMBER, "Net pay in rupees (digits only)"),
        "annual_income": (NUMBER, "Annual income in rupees ONLY if printed on the slip, else empty"),
    }),
    DocType("self_declaration", "Self-declaration of income", "आय का स्व-घोषणा पत्र",
            "A signed self-declaration of family income.", {
                "name": (TEXT, "Declarant name in LATIN exactly as printed"), "name_hi": _NAME_HI,
                "relation": (TEXT, "Relation line in Latin, e.g. 'son of Ramsewak Yadav'"),
                "address": _ADDR, "address_hi": _ADDR_HI,
                "annual_income": (NUMBER, "Total annual family income in rupees (digits only)"),
                "income_sources": (TEXT, "Income sources listed, comma-separated, in English"),
                "date": (DATE, "Date exactly as printed"), "place": (TEXT, "Place, as printed"),
            }),
    DocType("death_certificate", "Death certificate", "मृत्यु प्रमाण पत्र", "A death certificate.", {
        "deceased_name": (TEXT, "Name of the deceased in LATIN exactly as printed"),
        "deceased_name_hi": (TEXT, "Name of the deceased in DEVANAGARI, if printed"),
        "sex": (TEXT, "Sex in English"), "date_of_death": (DATE, "Date of death exactly as printed"),
        "place_of_death": (TEXT, "Place of death in Latin"),
        "spouse_name": (TEXT, "Name of wife/husband in LATIN exactly as printed"),
        "spouse_name_hi": (TEXT, "Name of wife/husband in DEVANAGARI, if printed"),
        "registration_number": (TEXT, "Registration number"),
        "registration_date": (DATE, "Date of registration exactly as printed"),
        "issue_date": (DATE, "Date of issue exactly as printed"), "address": _ADDR,
    }),
    DocType("income_certificate", "Income certificate", "आय प्रमाण पत्र", "An issued income certificate.", {
        "name": _NAME, "certificate_number": (TEXT, "Certificate number"),
        "annual_income": (NUMBER, "Annual income in rupees (digits only)"),
        "issue_date": (DATE, "Date of issue exactly as printed"),
        "issuing_authority": (TEXT, "Issuing authority"),
    }),
    DocType("bank_passbook", "Bank passbook", "बैंक पासबुक", "First page of a bank passbook.", {
        "account_holder": (TEXT, "Account holder name in LATIN exactly as printed"),
        "account_number": (ID, "Account number exactly as printed"),
        "ifsc": (TEXT, "IFSC code"), "bank_name": (TEXT, "Bank name"),
    }),
]}

_ALIASES = {a: d.id for d in DOC_TYPES.values() for a in d.aliases}


def resolve_doc_type(doc_type: str) -> DocType | None:
    key = (doc_type or "").strip().lower()
    return DOC_TYPES.get(_ALIASES.get(key, key))


def generic_doc_type(doc_id: str, field_names: list[str]) -> DocType:
    """A schema for a document a spec mentions but this module has no template for."""
    return DocType(doc_id, doc_id.replace("_", " ").title(), "", f"A '{doc_id}' document.",
                   {f: (TEXT, f"'{f}' exactly as printed") for f in field_names})


def json_schema(doc: DocType) -> dict:
    """Response schema for the vision model (JSON Schema subset accepted by Gemini and Groq).

    Every field is {value, confidence}; an absent field has value "" and confidence 0.
    """
    fld = {"type": "object", "properties": {"value": {"type": "string"}, "confidence": {"type": "number"}},
           "required": ["value", "confidence"]}
    props: dict = {
        "doc_type_detected": {"type": "string", "enum": [*DOC_TYPES, *_ALIASES, "other"]},
        "is_specimen": {"type": "boolean"},
        "legibility": {"type": "string", "enum": ["good", "fair", "poor"]},
        "fields": {"type": "object", "properties": {f: fld for f in doc.fields}, "required": list(doc.fields)},
        "notes": {"type": "array", "items": {"type": "string"}},
    }
    required = ["doc_type_detected", "is_specimen", "legibility", "fields"]
    if doc.members:
        props["members"] = {"type": "array", "items": {
            "type": "object", "required": ["name", "name_hi", "relation", "age", "confidence"],
            "properties": {"name": {"type": "string"}, "name_hi": {"type": "string"},
                           "relation": {"type": "string"}, "age": {"type": "integer"},
                           "confidence": {"type": "number"}}}}
        required.append("members")
    return {"type": "object", "properties": props, "required": required}
