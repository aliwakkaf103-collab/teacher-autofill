import pathlib, types
from autofill import gforms, matcher
from autofill.flow import Bot
from autofill.vault import Vault

HTML = (pathlib.Path(__file__).parent / "fixtures/competition_form.html").read_text()
URL = "https://docs.google.com/forms/d/e/X/viewform"
PROFILE = {"full_name": "علي وقاف", "phone": "0944000000", "institution": "مدرسة الاختبار", "residence": "حمص"}


def test_parse_identity_fields():
    f = gforms.parse_form(HTML, URL)
    assert "الاسم الثلاثي" in [x.title for x in f.fields] and len(f.fields) > 4
    assert f.action_url.endswith("/formResponse")


def test_plan_fills_identity_only():
    f = gforms.parse_form(HTML, URL)
    ans, human, _ = matcher.plan(f.fields, PROFILE)
    assert len(ans) == 4 and "حمص" in ans.values()
    assert all(not matcher.key_for(h.title) for h in human)


def test_institution_not_confused_with_name():
    assert matcher.key_for("اسم المؤسسة الحكومية التي تعمل بها") == "institution"
    assert matcher.key_for("الاسم الثلاثي") == "full_name"


def test_vault_encrypted_and_delete(tmp_path):
    p = tmp_path / "v.json"
    v = Vault(str(p), Vault.new_key())
    v.put(1, PROFILE)
    assert "علي" not in p.read_text()
    assert v.get(1) == PROFILE and v.delete(1) and v.get(1) == {}


def test_flow_never_submits_with_unanswered_required(tmp_path):
    posts = []
    http = types.SimpleNamespace(post=lambda *a, **k: posts.append(k))
    resp = types.SimpleNamespace(text=HTML, url=URL)
    b = Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), http, fetch=lambda u: resp)
    b.v.put(5, PROFILE)
    out = b.handle(5, "https://forms.gle/abc")
    assert "الاسم الثلاثي" in out and "علي وقاف" in out
    assert "1)" in out or "إلزامية" in out
    b.handle(5, "نعم")
    assert posts == []


def test_no_profile_no_fetch(tmp_path):
    b = Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), None, fetch=lambda u: 1 / 0)
    assert "تسجيل" in b.handle(9, "https://forms.gle/abc")


def test_inchat_answers_then_confirm_then_submit(tmp_path):
    posts = []
    http = types.SimpleNamespace(post=lambda *a, **k: posts.append(k) or types.SimpleNamespace(status_code=200, url=URL.replace("/viewform", "/formResponse"), text='<div class="freebirdFormviewerViewResponseConfirmationMessage">Saved</div>'))
    resp = types.SimpleNamespace(text=HTML, url=URL)
    b = Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), http, fetch=lambda u: resp)
    b.v.put(5, PROFILE)
    out = b.handle(5, "https://forms.gle/abc")
    for _ in range(30):
        st = b.state[5]
        if st["mode"] != "ask":
            break
        f = st["queue"][0]
        out = b.handle(5, "١" if f.options else "جواب")
    assert b.state[5]["mode"] == "confirm" and posts == []
    assert "✅" in b.handle(5, "نعم") and len(posts) == 1
    assert 5 not in b.state


def test_missing_required_profile_field_is_asked_not_sent_blank(tmp_path):
    http = types.SimpleNamespace(post=lambda *a, **k: 1 / 0)
    resp = types.SimpleNamespace(text=HTML, url=URL)
    b = Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), http, fetch=lambda u: resp)
    b.v.put(5, {"full_name": "علي"})
    out = b.handle(5, "https://forms.gle/abc")
    assert b.state[5]["mode"] == "ask"
    assert any("هاتف" in f.title for f in b.state[5]["queue"])
