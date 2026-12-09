from autofill import gforms, matcher, profile
from autofill.flow import Bot
from autofill.gforms import Field, Form
from autofill.vault import Vault


def _bot(tmp_path):
    return Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), None)


def test_schema_and_matcher_share_keys():
    from autofill.aliases import ALIASES
    assert set(profile.KEYS) == set(ALIASES)
    assert len(profile.KEYS) == len(set(profile.KEYS)) >= 80


def test_matcher_new_fields():
    cases = {"اسم الأب": "father_name", "اسم الأم": "mother_name", "تاريخ الميلاد": "birth_date",
             "الرقم الوطني": "national_id", "الرقم الوظيفي": "employee_id", "المديرية": "directorate",
             "المسمى الوظيفي": "job_title", "سنة التخرج": "grad_year", "المؤهل العلمي": "qualification",
             "اسم المؤسسة الحكومية التي تعمل بها": "institution", "الاسم الثلاثي": "full_name",
             "اسم المدرسة": "school", "المادة التي تدرسها": "subject"}
    for title, key in cases.items():
        assert matcher.key_for(title) == key, title


def test_validators():
    assert profile.validate("date", "٢٠/٥/١٩٩٠") == (True, "1990-05-20")
    assert profile.validate("date", "1990-5-20") == (True, "1990-05-20")
    assert not profile.validate("date", "abc")[0]
    assert not profile.validate("digits", "12a")[0]
    assert profile.validate("phone", "+963 944 000 000")[0]
    assert not profile.validate("email", "x@y")[0]
    assert profile.validate("gender", "انثى") == (True, "أنثى")


def test_full_registration_skip_review_confirm(tmp_path):
    b = _bot(tmp_path)
    out = b.handle(1, "تسجيل")
    assert "1/" in out and "[الهوية]" in out and "مشفّرة" in out and "احذف بياناتي" in out
    answers = {"full_name": "علي وقاف", "birth_date": "20/5/2004", "gender": "ذكر", "phone": "0944000000"}
    for _ in range(len(profile.FIELDS)):
        key = profile.FIELDS[b.state[1]["i"]][1]
        out = b.handle(1, answers.get(key, "تخطي"))
        if b.state[1]["mode"] == "review":
            break
    assert "ملفك" in out and "علي وقاف" in out and "2004-05-20" in out
    assert b.v.get(1) == {}  # nothing stored before confirm
    assert "تم الحفظ" in b.handle(1, "تأكيد")
    saved = b.v.get(1)
    assert saved["full_name"] == "علي وقاف" and "father_name" not in saved


def test_invalid_answer_reasks_same_question(tmp_path):
    b = _bot(tmp_path)
    b.handle(1, "تسجيل")
    while profile.FIELDS[b.state[1]["i"]][1] != "birth_date":
        b.handle(1, "تخطي")
    i = b.state[1]["i"]
    assert "التاريخ" in b.handle(1, "مو تاريخ") and b.state[1]["i"] == i


def test_edit_one_field_then_save(tmp_path):
    b = _bot(tmp_path)
    b.v.put(2, {"full_name": "قديم", "phone": "0911111111"})
    assert "تعديل" in b.handle(2, "تسجيل")  # existing profile: no silent restart
    assert "رقم" in b.handle(2, "تعديل")
    n = profile.KEYS.index("full_name") + 1
    b.handle(2, str(n))
    assert "جديد" in b.handle(2, "اسم جديد")
    b.handle(2, "تأكيد")
    assert b.v.get(2)["full_name"] == "اسم جديد" and b.v.get(2)["phone"] == "0911111111"


def test_restart_requires_explicit_command(tmp_path):
    b = _bot(tmp_path)
    b.v.put(3, {"full_name": "x"})
    b.handle(3, "تسجيل جديد")
    assert b.state[3]["mode"] == "reg" and b.state[3]["p"] == {}


def test_date_field_posts_year_month_day():
    f = Form("t", "u", [Field("تاريخ الميلاد", "date", 9, False)], fbzx="z")
    p = gforms.build_payload(f, {9: "2004-05-20"})
    assert p["entry.9_year"] == "2004" and p["entry.9_month"] == "5" and p["entry.9_day"] == "20" and "entry.9" not in p
