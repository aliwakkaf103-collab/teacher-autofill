"""Profile schema: every field a Syrian teacher is asked for across ministry/competition forms.
Grouped, Arabic-first, all skippable. Keys are shared with matcher.RULES."""
from __future__ import annotations
import re

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

# (group, key, short Arabic question, validator)
FIELDS = [
    ("الهوية", "full_name", "اسمك الثلاثي؟", None),
    ("الهوية", "first_name", "الاسم الأول؟", None),
    ("الهوية", "last_name", "النسبة (الكنية)؟", None),
    ("الهوية", "father_name", "اسم الأب؟", None),
    ("الهوية", "mother_name", "اسم الأم الثلاثي؟", None),
    ("الهوية", "birth_date", "تاريخ الميلاد؟ (مثال 1990/5/20)", 'date'),
    ("الهوية", "birth_place", "مكان الولادة؟", None),
    ("الهوية", "gender", "الجنس؟ (ذكر / أنثى)", 'gender'),
    ("الهوية", "nationality", "الجنسية؟", None),
    ("الهوية", "national_id", "الرقم الوطني؟", 'digits'),
    ("الهوية", "self_number", "الرقم الذاتي؟", 'digits'),
    ("الهوية", "civil_registry", "مكان ورقم القيد؟", None),
    ("الهوية", "civil_amana", "الأمانة (كما في الهوية)؟", None),
    ("الهوية", "id_governorate", "المحافظة (كما في الهوية)؟", None),
    ("التواصل", "phone", "رقم هاتفك (واتساب)؟", 'phone'),
    ("التواصل", "phone2", "رقم تواصل ثاني؟", 'phone'),
    ("التواصل", "email", "بريدك الإلكتروني؟", 'email'),
    ("السكن", "residence", "محافظة الإقامة الحالية؟", None),
    ("السكن", "res_district", "المنطقة؟", None),
    ("السكن", "res_subdistrict", "الناحية؟", None),
    ("السكن", "res_town", "البلدة؟", None),
    ("السكن", "res_sector", "القطاع؟", None),
    ("السكن", "res_block", "الكتلة؟", None),
    ("السكن", "res_building", "رقم المسكن؟", None),
    ("السكن", "res_floor", "الطابق؟", None),
    ("السكن", "res_apartment", "رقم الشقة؟", None),
    ("السكن", "address", "عنوانك التفصيلي (نص واحد)؟", None),
    ("السكن", "housing_type", "نوع السكن؟ (مثال: ملك، إيجار)", None),
    ("العمل", "institution", "الجهة الحكومية التي تعمل بها؟", None),
    ("العمل", "directorate", "المديرية؟ (مثال: تربية حمص)", None),
    ("العمل", "school", "اسم مدرستك؟", None),
    ("العمل", "job_title", "العمل الحالي / المسمى الوظيفي؟", None),
    ("العمل", "employee_id", "الرقم الوظيفي؟", 'digits'),
    ("العمل", "hire_date", "تاريخ التعيين؟", 'date'),
    ("العمل", "start_date", "تاريخ المباشرة؟", 'date'),
    ("العمل", "current_start_date", "تاريخ المباشرة بالعمل الحالي؟", 'date'),
    ("العمل", "years_experience", "سنوات الخبرة؟", 'digits'),
    ("العمل", "subject", "المادة أو الاختصاص؟", None),
    ("العمل", "grades", "الصفوف التي تدرّسها؟", None),
    ("الملاك", "job_category", "الفئة الوظيفية؟", None),
    ("الملاك", "hire_job", "الوظيفة المعيّن عليها (قرار التعيين الأول)؟", None),
    ("الملاك", "cadre", "الملاك / المهمة الحالية؟", None),
    ("الملاك", "main_dept", "المجمع الأصلي / الإدارة؟", None),
    ("الملاك", "org_level_1", "السوية التنظيمية الأولى؟", None),
    ("الملاك", "org_level_2", "السوية التنظيمية الثانية؟", None),
    ("الملاك", "org_level_3", "السوية التنظيمية الثالثة؟", None),
    ("الملاك", "org_level_4", "السوية التنظيمية الرابعة؟", None),
    ("الملاك", "org_level_5", "السوية التنظيمية الخامسة؟", None),
    ("الملاك", "shamcash", "رقم شام كاش؟", 'digits'),
    ("الملاك", "salary", "الراتب المقبوض؟", 'digits'),
    ("الملاك", "prev_jobs", "المواقع الوظيفية السابقة وأماكنها؟", None),
    ("الملاك", "qualitative_raise", "هل أنت خاضع للزيادة النوعية؟ (نعم / لا)", None),
    ("التعليم", "qualification", "آخر شهادة حاصل عليها؟", None),
    ("التعليم", "hire_degree", "الشهادة المعيّن عليها؟", None),
    ("التعليم", "college", "الكلية؟", None),
    ("التعليم", "department", "القسم؟", None),
    ("التعليم", "specialty", "الاختصاص الدقيق؟", None),
    ("التعليم", "university", "الجامعة؟", None),
    ("التعليم", "degree_date", "تاريخ الحصول على الشهادة؟", 'date'),
    ("التعليم", "degree_issuer", "الجهة المانحة للشهادة؟", None),
    ("التعليم", "gpa", "المعدل؟", None),
    ("التعليم", "grad_year", "سنة التخرج؟", 'digits'),
    ("التعليم", "degree2_specialty", "اختصاص الشهادة الثانية (إن وجدت)؟", None),
    ("التعليم", "degree2_issuer", "الجهة المانحة للشهادة الثانية؟", None),
    ("التعليم", "degree2_year", "عام الحصول على الشهادة الثانية؟", 'digits'),
    ("التعليم", "studying", "هل تتابع دراستك؟ (نعم / لا)", None),
    ("التعليم", "study_stage", "المرحلة التي تتابعها؟", None),
    ("الصحة", "blood_type", "زمرة الدم؟", None),
    ("الصحة", "health_status", "الحالة الصحية؟", None),
    ("الصحة", "health_desc", "شرح الحالة الصحية؟", None),
    ("الصحة", "health_date", "تاريخ الحالة الصحية؟", 'date'),
    ("الصحة", "disability_type", "نوع الإعاقة (إن وجدت)؟", None),
    ("الصحة", "disability_cause", "سبب الإعاقة؟", None),
    ("العائلة", "marital_status", "الوضع العائلي؟ (مثال: متزوج، أعزب)", None),
    ("العائلة", "wives_count", "عدد الزوجات؟", 'digits'),
    ("العائلة", "spouse_name", "اسم الزوج/الزوجة الثلاثي؟", None),
    ("العائلة", "spouse_works", "هل الزوج/الزوجة عامل؟ (نعم / لا)", None),
    ("العائلة", "spouse_employer", "الجهة التي يعمل بها الزوج/الزوجة؟", None),
    ("العائلة", "sons_count", "عدد الأولاد الذكور؟", 'digits'),
    ("العائلة", "daughters_count", "عدد الأولاد الإناث؟", 'digits'),
    ("العائلة", "sons_working", "عدد الأولاد الذكور العاملين؟", 'digits'),
    ("العائلة", "daughters_working", "عدد الأولاد الإناث العاملين؟", 'digits'),
]
KEYS = [f[1] for f in FIELDS]
LABELS = {f[1]: f[2].split("؟")[0] for f in FIELDS}
SKIP = {"تخطي", "تخطّي", "skip", "-"}
SKIP_GROUP = {"تخطي المجموعة", "تخطي القسم"}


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
