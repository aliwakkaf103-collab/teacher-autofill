from autofill import enketo, flow, kobo
from autofill.vault import Vault


def test_enketo_url_dispatches_to_enketo_before_kobo(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(enketo, "fetch_form", lambda c, u: called.append("enketo") or (_ for _ in ()).throw(ValueError("stop")))
    monkeypatch.setattr(kobo, "fetch_form", lambda c, u: called.append("kobo") or (_ for _ in ()).throw(ValueError("stop")))
    b = flow.Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), None)
    b.v.put(1, {"full_name": "x"})
    out = b.handle(1, "https://ee.kobotoolbox.org/x/kDK7Ypd0")
    assert called == ["enketo"] and "Enketo" in out and 1 not in b.state
