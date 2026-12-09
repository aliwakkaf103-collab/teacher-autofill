import pathlib, types
from autofill import gforms, matcher, profile
from autofill.flow import Bot
from autofill.vault import Vault

HTML = (pathlib.Path(__file__).parent / "fixtures/competition_form.html").read_text()
URL = "https://docs.google.com/forms/d/e/X/viewform"


def test_wording_variants_hit_the_same_field():
    for t in ["الاسم الثلاثي", "الاسم الكامل", "اسم المعلم", "اسم الموظف", "Full Name"]:
        assert matcher.key_for(t) == "full_name", t
    for t in ["رقم الهاتف", "رقم الموبايل", "رقم التواصل", "Phone", "رقم الواتساب"]:
        assert matcher.key_for(t) == "phone", t


def test_unknown_wording_is_not_guessed():
    assert matcher.key_for("ما رأيك بالنزاهة في بيئة العمل؟") is None
    assert matcher.key_for("اسم الحيوان المفضل") is None


def test_learned_alias_beats_builtin_and_is_per_user():
    assert matcher.key_for("رقم الواتس للتواصل السريع", {matcher.norm("رقم الواتس للتواصل السريع"): "phone2"}) == "phone2"
    assert matcher.key_for("رقم الواتس للتواصل السريع") != "phone2"


def test_teach_new_wording_from_chat_persists(tmp_path):
    html = HTML.replace("اسم المؤسسة الحكومية التي تعمل بها", "جهة الانتساب الوظيفي")
    resp = types.SimpleNamespace(text=html, url=URL)
    b = Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), types.SimpleNamespace(post=lambda *a, **k: 1 / 0), fetch=lambda u: resp)
    b.v.put(5, {"full_name": "علي", "phone": "0944000000", "residence": "حمص"})
    b.handle(5, URL)
    st = b.state[5]
    assert any("جهة الانتساب" in f.title for f in st["queue"])  # unknown wording: asked, not guessed
    for _ in range(60):
        st = b.state[5]
        if st["mode"] != "ask":
            break
        f = st["queue"][0]
        b.handle(5, "مدرسة النور" if "جهة الانتساب" in f.title else ("1" if f.options else "جواب"))
    out = b.handle(5, "ملخص؟")
    assert "احفظ" in out or b.state[5].get("cand")
    idx = profile.KEYS.index("institution") + 1
    b.handle(5, "احفظ")
    for _ in range(10):
        if b.state[5]["mode"] != "learn":
            break
        title = b.state[5]["cand"][0][0]
        b.handle(5, str(idx) if "جهة الانتساب" in title else "تخطي")
    saved = b.v.get(5)
    assert saved["institution"] == "مدرسة النور"
    # next time the same wording fills itself
    b.state.pop(5)
    b.handle(5, URL)
    assert not any("جهة الانتساب" in f.title for f in b.state[5]["queue"])


def test_skip_group_jumps_to_next_group(tmp_path):
    b = Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), None)
    b.handle(1, "تسجيل")
    out = b.handle(1, "تخطي المجموعة")
    assert "[التواصل]" in out


def test_long_option_list_is_searched_not_dumped(tmp_path):
    opts = [f"خيار {i}" for i in range(60)] + ["حمص الجديدة", "حمص القديمة"]
    f = gforms.Field("المنطقة", "dropdown", 3, True, opts)
    b = Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), None)
    st = {"form": gforms.Form("t", "", [f]), "answers": {}, "human": [f], "queue": [f], "mode": "ask"}
    assert "اكتب اسم" in b._ask(st) and len(b._ask(st)) < 200
    assert "ما لقيت" in b._choose(st, f, opts, "zzz")[1]
    assert b._choose(st, f, opts, "الجديدة") == ("حمص الجديدة", None)
    val, msg = b._choose(st, f, opts, "يار")
    assert val is None and "اسماً أدق" in msg
    val, msg = b._choose(st, f, opts, "حمص")
    assert val is None and "أي واحد" in msg  # 5, 50..59 -> numbered pick list
    assert b._choose(st, f, opts, "2") == (st["pick"][1], None)
