import types
from autofill import gforms
from autofill.flow import Bot
from autofill.vault import Vault

URL = "https://docs.google.com/forms/d/e/X/viewform"


def mk(tmp_path, profile, opts, mp):
    f = gforms.Field("المحافظة", "dropdown", 11, False, opts)
    form = gforms.Form("t", "", [f])
    form.form_id = "X"
    b = Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), None, fetch=lambda u: None)
    b.v.put(5, profile)
    b._parse = form
    mp.setattr(gforms, "parse_form", lambda html, url="": form)
    b.fetch = lambda u: types.SimpleNamespace(text="", url=URL)
    return b


def test_rejected_stored_value_is_flagged_asked_and_saved_on_ehfaz(tmp_path, monkeypatch):
    b = mk(tmp_path, {"residence": "طرطس"}, ["حمص", "دمشق", "حلب"], monkeypatch)
    out = b.handle(5, URL)
    assert "مو من خيارات" in out and "طرطس" in out   # shown in preview, not sent
    assert b.state[5]["mode"] == "ask"                # optional field, but re-asked
    out = b.handle(5, "1")                            # corrected: حمص
    assert b.state[5]["answers"][11] == "حمص" and "احفظ" in out
    assert b.v.get(5)["residence"] == "طرطس"       # not changed until «احفظ»
    b.handle(5, "احفظ")
    assert b.v.get(5)["residence"] == "حمص"         # permanent fix of the profile field
    b.state.pop(5)
    assert "مو من خيارات" not in b.handle(5, URL)     # next time it just fills


def test_correction_without_ehfaz_never_touches_profile(tmp_path, monkeypatch):
    b = mk(tmp_path, {"residence": "طرطس"}, ["حمص", "دمشق"], monkeypatch)
    b.handle(5, URL); b.handle(5, "2")
    b.handle(5, "لا")
    assert b.v.get(5)["residence"] == "طرطس"
