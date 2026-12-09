"""Save-once flow: answers the teacher keeps («احفظ الكل») are reused; only new questions are asked."""
import types
from autofill import gforms
from autofill.flow import Bot
from autofill.vault import Vault

URL = "https://docs.google.com/forms/d/e/X/viewform"


def mk(tmp_path, mp, fields):
    form = gforms.Form("t", "", fields)
    form.form_id = "X"
    b = Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), None, fetch=lambda u: None)
    b.v.put(5, {"full_name": "اسم تجريبي"})
    mp.setattr(gforms, "parse_form", lambda html, url="": form)
    b.fetch = lambda u: types.SimpleNamespace(text="", url=URL)
    return b


def fill(b):
    """answer every queued question in whatever order the bot asks them"""
    ans = {1: "12", 2: "مجمع الوعر", 3: "2"}
    out = ""
    while b.state[5]["mode"] == "ask":
        out = b.handle(5, ans[b.state[5]["queue"][0].entry_id])
    return out


def F():
    return [gforms.Field("عدد الصفوف في المدرسة", "short", 1, True, []),
            gforms.Field("اسم المجمع التربوي", "short", 2, True, []),
            gforms.Field("المرحلة", "dropdown", 3, True, ["ابتدائي", "اعدادي"])]


def test_saved_answers_reused_and_no_submit(tmp_path, monkeypatch):
    b = mk(tmp_path, monkeypatch, F())
    b.handle(5, URL)
    out = fill(b)
    assert "احفظ الكل" in out
    assert "حفظت 3" in b.handle(5, "احفظ الكل")
    assert set(b.v.get(5)["_saved"].values()) == {"12", "مجمع الوعر", "اعدادي"}
    b.handle(5, "لا")
    out = b.handle(5, URL)
    assert b.state[5]["mode"] == "confirm" and "من محفوظاتك" in out and "12" in out
    assert not b.state[5]["queue"]                       # nothing left to ask
    out = b.handle(5, "جدّد")                           # something changed: re-ask
    assert b.state[5]["mode"] == "ask" and len(b.state[5]["queue"]) == 3


def test_saved_option_not_in_list_is_asked(tmp_path, monkeypatch):
    b = mk(tmp_path, monkeypatch, F())
    b.handle(5, URL); fill(b); b.handle(5, "احفظ الكل"); b.handle(5, "لا")
    fs = F(); fs[2] = gforms.Field("المرحلة", "dropdown", 3, True, ["ثانوي"])
    monkeypatch.setattr(gforms, "parse_form", lambda html, url="": (lambda f: (setattr(f, "form_id", "X"), f)[1])(gforms.Form("t", "", fs)))
    out = b.handle(5, URL)
    assert [f.entry_id for f in b.state[5]["queue"]] == [3]


def test_view_and_delete_saved(tmp_path, monkeypatch):
    b = mk(tmp_path, monkeypatch, F())
    b.handle(5, URL); fill(b); b.handle(5, "احفظ الكل")
    assert "عدد الصفوف" in b.handle(5, "محفوظاتي")
    assert "تم مسح" in b.handle(5, "امسح المحفوظات")
    assert "_saved" not in b.v.get(5)

