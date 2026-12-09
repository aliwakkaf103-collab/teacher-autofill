"""Map form field titles (Arabic/English) to profile keys. Deterministic, no model."""
from __future__ import annotations
import re
from .gforms import Field

RULES = {
    "father_name": r"اسم الاب|اسم والد",
    "mother_name": r"اسم الام|اسم والده",
    "birth_place": r"مكان الولاده|محل الولاده|مكان الميلاد",
    "birth_date": r"تاريخ الميلاد|تاريخ الولاده|المواليد|birth",
    "hire_date": r"تاريخ التعيين|تاريخ المباشره|hire date",
    "national_id": r"الرقم الوطني|رقم الهويه|national\s*id|id number",
    "employee_id": r"الرقم الوظيفي|رقم الموظف|رقم التعيين|employee\s*id",
    "gender": r"الجنس|gender|\bsex\b",
    "phone": r"هاتف|جوال|موبايل|واتساب|phone|mobile|whatsapp",
    "email": r"بريد|ايميل|e-?mail",
    "directorate": r"المديريه|directorate",
    "institution": r"المؤسسه|الجهه|مكان العمل|institution|employer|organization",
    "school": r"المدرسه|school",
    "job_title": r"المسمى الوظيفي|job title|position",
    "years_experience": r"سنوات الخبره|years of experience|experience",
    "grades": r"الصفوف|grades",
    "subject": r"المادة|الاختصاص|التخصص|subject|specialty",
    "qualification": r"المؤهل|الشهاده|الدرجه العلميه|qualification|degree",
    "university": r"الجامعه|university",
    "grad_year": r"سنه التخرج|graduation year",
    "residence": r"الاقامه|المحافظه|السكن|residence|governorate",
    "address": r"العنوان|address",
    "full_name": r"الاسم|full\s*name|^name$|your name",
}
ORDER = list(RULES)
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
