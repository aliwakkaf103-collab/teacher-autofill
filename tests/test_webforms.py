import pathlib, types
import pytest
from autofill import webforms, gforms
from autofill.flow import Bot
from autofill.vault import Vault

FIX = pathlib.Path(__file__).parent / "fixtures"
PORTAL = (FIX / "portal_form.html").read_text()
CAPTCHA = (FIX / "portal_captcha.html").read_text()
URL = "https://portal.example.sy/forms/transfer"


def test_parse_generic_form_fields_labels_options():
    f = webforms.parse_html_form(PORTAL, URL)
    titles = {x.title: x for x in f.fields}
    assert f.title == "طلب نقل" and f.method == "post" and f.action_url == "https://portal.example.sy/submit"
    assert set(titles) >= {"الاسم الثلاثي", "رقم الهاتف", "المحافظة", "تاريخ الميلاد", "ملاحظات"}
    assert titles["الاسم الثلاثي"].required and not titles["رقم الهاتف"].required
    assert titles["المحافظة"].options == ["حمص", "دمشق"] and titles["المحافظة"].kind == "dropdown"
    assert titles["تاريخ الميلاد"].kind == "date"
    sex = [x for x in f.fields if x.kind == "radio"][0]
    assert sex.options == ["ذكر", "أنثى"] and sex.title == "الجنس"
    assert f.hidden == {"csrf": "tok123"} and not f.protection  # search form ignored


def test_payload_maps_labels_to_values_and_keeps_csrf():
    f = webforms.parse_html_form(PORTAL, URL)
    ids = {x.title: x.entry_id for x in f.fields}
    pay = webforms.build_payload(f, {ids["المحافظة"]: "دمشق", ids["الاسم الثلاثي"]: "علي"})
    assert pay == {"csrf": "tok123", "gov": "12", "full_name": "علي"}


def test_detect_platforms():
    assert webforms.detect("https://forms.office.com/r/abc") == "Microsoft Forms"
    assert webforms.detect("https://form.typeform.com/to/x") == "Typeform"
    assert webforms.detect("https://form.jotform.com/123", "<form>") == "Jotform"
    assert webforms.detect("https://x.org/f", PORTAL) == "html"
    assert webforms.detect("https://docs.google.com/forms/d/e/X/viewform") == "google"
    assert webforms.detect("https://x.org/", "<p>hi</p>") == "unknown"


def test_captcha_detected_and_submit_refuses():
    f = webforms.parse_html_form(CAPTCHA, URL)
    assert f.protection == "captcha"
    class C:
        def post(self, *a, **k): raise AssertionError("must not post")
    assert webforms.submit(C(), f, {1: "x"}) is False


def test_password_field_marks_login_required():
    f = webforms.parse_html_form(PORTAL.replace('<textarea', '<input type="password" name="pw"><textarea'), URL)
    assert f.login_required


def bot(tmp, html, calls):
    class C:
        def post(self, url, data=None, **k):
            calls.append((url, data)); return types.SimpleNamespace(status_code=200, url=url)
    b = Bot(Vault(str(tmp / "v.json"), Vault.new_key()), C(), fetch=lambda u: types.SimpleNamespace(text=html, url=URL))
    b.v.put(5, {"full_name": "علي أحمد", "phone": "0944000000", "residence": "حمص"})
    return b


def test_flow_generic_form_preview_then_post_only_after_yes(tmp_path):
    calls = []
    b = bot(tmp_path, PORTAL, calls)
    out = b.handle(5, URL)
    assert "الاسم الثلاثي: علي أحمد" in out and "المحافظة: حمص" in out and calls == []
    for _ in range(10):  # answer anything still asked (sex radio, date, etc.)
        if b.state[5]["mode"] != "ask": break
        f = b.state[5]["queue"][0]
        b.handle(5, "1" if f.options else ("1990/5/20" if f.kind == "date" else "x"))
    b.handle(5, "لا")
    assert calls == []
    b.handle(5, URL)
    for _ in range(10):
        if b.state[5]["mode"] != "ask": break
        f = b.state[5]["queue"][0]
        b.handle(5, "1" if f.options else ("1990/5/20" if f.kind == "date" else "x"))
    assert "تم" in b.handle(5, "نعم") or "أُرسل" in "".join(str(c) for c in calls) or calls
    assert calls and calls[0][1]["csrf"] == "tok123" and calls[0][1]["gov"] == "11"


def test_flow_captcha_form_never_posts_and_says_why(tmp_path):
    calls = []
    b = bot(tmp_path, CAPTCHA, calls)
    out = b.handle(5, URL)
    assert "كابتشا" in out and "علي أحمد" in out and calls == [] and 5 not in b.state


def test_flow_js_platform_is_honest(tmp_path):
    calls = []
    b = bot(tmp_path, "<html></html>", calls)
    out = b.handle(5, "https://forms.office.com/r/abc123")
    assert "Microsoft Forms" in out and calls == []
