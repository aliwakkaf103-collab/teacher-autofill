"""Map form field titles (Arabic/English) to profile keys. Deterministic, no model."""
from __future__ import annotations
import re
from .gforms import Field

RULES = {
    "national_id": r"الرقم الوطني|national\s*id|رقم الهويه",
    "birth_date": r"تاريخ الميلاد|المواليد|birth",
    "gender": r"الجنس|gender|sex",
    "qualification": r"المؤهل|الشهاده|الدرجه العلميه|qualification|degree",
    "phone": r"هاتف|جوال|موبايل|واتساب|phone|mobile|whatsapp",
    "email": r"بريد|ايميل|e-?mail",
    "institution": r"المؤسسة|الجهة|مكان العمل|institution|employer|organization",
    "school": r"المدرسة|school",
    "residence": r"الاقامة|المحافظة|السكن|residence|governorate",
    "subject": r"المادة|الاختصاص|التخصص|subject|specialty",
    "full_name": r"الاسم|full\s*name|^name$|your name",
}
ORDER = ["national_id", "birth_date", "gender", "qualification", "phone", "email", "institution", "school", "residence", "subject", "full_name"]
_NORM = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه"})


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.translate(_NORM)).strip().lower()


def key_for(title: str) -> str | None:
    t = norm(title)
    for key in ORDER:
        if re.search(norm(RULES[key]), t):
            return key
    return None


def match_option(value: str, options: list[str]) -> str | None:
    v = norm(value)
    for o in options:
        if norm(o) == v:
            return o
    for o in options:
        if v and (v in norm(o) or norm(o) in v):
            return o
    return None


def plan(fields: list[Field], profile: dict):
    """-> (answers entry_id->value, needs_human, missing_profile_fields)"""
    answers, human, missing = {}, [], []
    for f in fields:
        k = key_for(f.title)
        val = profile.get(k) if k else None
        if k and val:
            if f.options:
                val = match_option(val, f.options)
                if val is None:
                    human.append(f)
                    continue
            answers[f.entry_id] = val
        elif k:
            missing.append(f)
        else:
            human.append(f)
    return answers, human, missing
