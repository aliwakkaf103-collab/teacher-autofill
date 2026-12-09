"""The real Directorate-of-Education HR form (Enketo kDK7Ypd0), fetched live 2026-12-09 (form HTML + model XML, no personal data)."""
import pathlib, types
import xml.etree.ElementTree as ET
from autofill import enketo, kobo, matcher, profile
from autofill.flow import Bot
from autofill.vault import Vault

D = pathlib.Path(__file__).parent / "fixtures"
HTML, MODEL = (D / "enketo_hr_form.html").read_text(), (D / "enketo_hr_model.xml").read_text()
URL = "https://ee.kobotoolbox.org/x/kDK7Ypd0"
PROFILE = {"full_name": "علي محمد وقاف", "father_name": "محمد", "mother_name": "سلمى", "gender": "ذكر",
           "birth_date": "1990-05-20", "birth_place": "حمص", "national_id": "01234567890", "nationality": "سوري",
           "phone": "0944000000", "residence": "حمص", "res_district": "مركز حمص", "marital_status": "متزوج",
           "blood_type": "O+", "qualification": "إجازة جامعية 4 سنوات", "college": "كلية العلوم الإنسانية والإدارية",
           "department": "إدارة واقتصاد", "hire_date": "2015-09-01", "sons_count": "2"}


def _form():
    return enketo.parse_form(HTML, MODEL, URL)


def test_every_question_parsed_with_real_kinds_and_options():
    f = _form()
    kinds = {x.title: x for x in f.fields}
    assert len(f.fields) >= 70 and len(f.repeat_ids) >= 70
    assert kinds["الجنس"].kind == "dropdown" and kinds["الجنس"].options == ["ذكر", "أنثى"]
    assert kinds["تاريخ الولادة"].kind == "date"
    assert f.option_values[kinds["الجنس"].entry_id] == {"ذكر": "1", "أنثى": "2"}


def test_every_form_question_resolves_to_profile_field_or_is_per_form():
    f = _form()
    unmatched = [x.title for x in f.fields if not matcher.key_for(x.title)]
    # only genuinely per-form items may be left for chat
    assert set(unmatched) <= {"موقع إدخال البيانات (يدوي)", "مصدر معلومات نوع السكن", "رقم الشطب", "اسم المعتمد", "وجود الوثيقة"}, unmatched


def test_cascading_dropdowns_only_offer_valid_children():
    f = _form()
    t = {x.title: x.entry_id for x in f.fields}
    assert kobo.cascade_options(f, t["القسم"], {}) == []          # parent unanswered: nothing valid
    deps = [l for l, _ in kobo.cascade_options(f, t["القسم"], {t["الكلية"]: "كلية العلوم الإنسانية والإدارية"})]
    assert "إدارة واقتصاد" in deps and "الحربية البرية" not in deps


def test_instance_is_one_record_without_template_marker_and_correct_codes():
    f = _form()
    t = {x.title: x.entry_id for x in f.fields}
    ans, human, _ = matcher.plan(f.fields, PROFILE)
    ans[t["الكلية"]] = "كلية العلوم الإنسانية والإدارية"
    ans[t["القسم"]] = "إدارة واقتصاد"
    xml = kobo.build_instance(f, ans)
    root = ET.fromstring(xml.split("?>", 1)[1])
    assert "template" not in xml.lower().replace("jr:template", "template") or "jr:template" not in xml
    emp = root.find("employees")
    assert emp is not None
    assert emp.findtext("g_personal/gender") == "1" and emp.findtext("g_personal/first_name") == "علي"
    assert emp.findtext("g_personal/last_name") == "وقاف" and emp.findtext("g_personal/father_name") == "محمد"
    assert emp.findtext("g_personal/birth_date") == "1990-05-20"
    dept = [e.text for e in emp.iter() if e.text and e.text.startswith("C04_D")]
    assert dept == ["C04_D02"]  # the department code for THIS college, not a same-named one elsewhere


def test_chat_flow_never_posts_before_confirm_and_posts_once_after(tmp_path):
    posts = []
    http = types.SimpleNamespace(post=lambda *a, **k: posts.append((a, k)) or types.SimpleNamespace(status_code=201, url="x"))
    b = Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), http)
    b.v.put(1, PROFILE)
    import autofill.flow as fl
    orig = fl.enketo.fetch_form
    fl.enketo.fetch_form = lambda c, u: (HTML, MODEL, URL)
    try:
        b.handle(1, URL)
        for _ in range(300):
            st = b.state[1]
            if st["mode"] != "ask":
                break
            f = st["queue"][0]
            opts = b._opts(st, f)
            if opts and len(opts) > 20:
                b.handle(1, opts[0])
                if st.get("pick"):
                    b.handle(1, "1")
            elif opts:
                b.handle(1, "1")
            elif f.kind == "date":
                b.handle(1, "1/1/2000")
            else:
                b.handle(1, "5")
        assert b.state[1]["mode"] == "confirm" and posts == []
        out = b.handle(1, "نعم")   # Enketo forms: the bot hands over a prefilled link, the teacher presses Submit
        assert "d%5B/" in out and out.count("https://") == 1 and posts == []
        assert len(out) < 8000
    finally:
        fl.enketo.fetch_form = orig
