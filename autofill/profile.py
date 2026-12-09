"""Profile schema: every field a Syrian teacher is asked for across ministry/competition forms.
Grouped, Arabic-first, all skippable. Keys are shared with matcher.RULES."""
from __future__ import annotations
import re

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

# (group, key, short Arabic question, validator)
FIELDS = [
    ("الهوية", "full_name", "اسمك الثلاثي؟", None),
    ("الهوية", "father_name", "اسم الأب؟", None),
    ("الهوية", "mother_name", "اسم الأم؟", None),
    ("الهوية", "birth_date", "تاريخ الميلاد؟ (مثال 1990/5/20)", "date"),
    ("الهوية", "birth_place", "مكان الولادة؟", None),
    ("الهوية", "gender", "الجنس؟ (ذكر / أنثى)", "gender"),
    ("الهوية", "national_id", "الرقم الوطني؟", "digits"),
    ("التواصل", "phone", "رقم هاتفك (واتساب)؟", "phone"),
    ("التواصل", "email", "بريدك الإلكتروني؟", "email"),
    ("التواصل", "residence", "محافظة الإقامة؟", None),
    ("التواصل", "address", "عنوانك التفصيلي؟", None),
    ("العمل", "institution", "الجهة الحكومية التي تعمل بها؟", None),
    ("العمل", "directorate", "المديرية؟ (مثال: تربية حمص)", None),
    ("العمل", "school", "اسم مدرستك؟", None),
    ("العمل", "job_title", "المسمى الوظيفي؟ (مثال: معلم صف)", None),
    ("العمل", "employee_id", "الرقم الوظيفي؟", "digits"),
    ("العمل", "hire_date", "تاريخ التعيين؟", "date"),
    ("العمل", "years_experience", "سنوات الخبرة؟", "digits"),
    ("العمل", "subject", "المادة أو الاختصاص؟", None),
    ("العمل", "grades", "الصفوف التي تدرّسها؟", None),
    ("التعليم", "qualification", "المؤهل العلمي؟ (مثال: إجازة، دبلوم)", None),
    ("التعليم", "university", "الجامعة؟", None),
    ("التعليم", "grad_year", "سنة التخرج؟", "digits"),
]
KEYS = [f[1] for f in FIELDS]
LABELS = {f[1]: f[2].split("؟")[0] for f in FIELDS}
SKIP = {"تخطي", "تخطّي", "skip", "-"}


def parse_date(s: str):
    """-> (y, m, d) or None. Accepts d/m/y or y/m/d, Arabic digits, / - . separators."""
    t = s.translate(AR_DIGITS).strip()
    m = re.fullmatch(r"(\d{1,4})[/\-.](\d{1,2})[/\-.](\d{1,4})", t)
    if not m:
        return None
    a, b, c = (int(x) for x in m.groups())
    y, mo, d = (a, b, c) if len(m.group(1)) == 4 else (c, b, a)
    if not (1900 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31):
        return None
    return y, mo, d


def validate(kind: str | None, text: str):
    """-> (ok, normalized value or error text)"""
    t = text.translate(AR_DIGITS).strip() if kind in ("date", "digits", "phone") else text.strip()
    if kind is None:
        return (bool(t), t or "اكتب جواباً أو «تخطي».")
    if kind == "date":
        p = parse_date(t)
        return (True, "%04d-%02d-%02d" % p) if p else (False, "اكتب التاريخ هكذا: 1990/5/20")
    if kind == "digits":
        return (True, t) if t.isdigit() else (False, "أرقام فقط.")
    if kind == "phone":
        d = re.sub(r"[\s\-+()]", "", t)
        return (True, d) if d.isdigit() and 8 <= len(d) <= 15 else (False, "رقم هاتف غير صحيح.")
    if kind == "email":
        return (True, t) if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", t) else (False, "بريد غير صحيح.")
    if kind == "gender":
        if t in ("ذكر", "ذكر.", "male", "m"):
            return True, "ذكر"
        if t in ("أنثى", "انثى", "female", "f"):
            return True, "أنثى"
        return False, "اكتب: ذكر أو أنثى."
    return True, t


def summary(p: dict) -> str:
    out, grp = [], None
    for g, k, _, _ in FIELDS:
        if g != grp:
            out.append(f"\n{g}:")
            grp = g
        out.append(f"• {LABELS[k]}: {p.get(k) or '—'}")
    return "\n".join(out).strip()
