"""PINNED PRODUCT RULE (Ali, 2026-12-09): nothing is ever submitted without the teacher's explicit final confirm.
Public forms: the bot posts only inside Bot._submit, reached only by an explicit «نعم».
Sign-in forms: the bot never posts at all; the teacher presses Submit on Google's own page."""
import ast, pathlib, types
import pytest
from autofill import enketo, gforms, kobo
from autofill.flow import Bot
from autofill.structcache import StructCache
from autofill.vault import Vault

SRC = pathlib.Path(__file__).parent.parent / "autofill"
FIX = pathlib.Path(__file__).parent / "fixtures"
HTML = (FIX / "competition_form.html").read_text()
URL = "https://docs.google.com/forms/d/e/1FAIpQLSdbFRciM5qoVEC7BwXl7PFtOjRpjJFu0ijupyiMIgMok4nq3Q/viewform"
PROFILE = {"full_name": "علي", "phone": "0944000000", "institution": "م", "residence": "حمص"}
HTTP_WRITES = {"post", "put", "patch", "delete"}


def _is_submitter(call: ast.Call) -> str:
    f = call.func
    if isinstance(f, ast.Attribute):
        base = f.value
        base_name = base.attr if isinstance(base, ast.Attribute) else getattr(base, "id", "")
        if f.attr == "submit":
            return "submit"
        if f.attr in HTTP_WRITES and base_name in ("http", "client", "c"):
            return f.attr
    elif getattr(f, "id", "") == "submit":
        return "submit"
    return ""


def test_static_only_Bot__submit_can_call_a_submitter():
    for path in SRC.glob("*.py"):
        if path.name in ("gforms.py", "kobo.py", "enketo.py", "telegram.py", "webforms.py"):
            continue  # the submit implementations themselves, and the runner's Telegram API calls
        tree = ast.parse(path.read_text())
        for fn in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
            for call in [n for n in ast.walk(fn) if isinstance(n, ast.Call)]:
                name = _is_submitter(call)
                if name:
                    assert (path.name, fn.name) == ("flow.py", "_submit"), f"{path.name}:{fn.name} calls {name}()"


def test_telegram_runner_never_touches_form_submission():
    src = (SRC / "telegram.py").read_text()
    assert "gforms" not in src and "kobo" not in src and "submit" not in src


def _boom(*a, **k):
    raise AssertionError("submit called without explicit confirm")


@pytest.fixture
def guarded(tmp_path, monkeypatch):
    monkeypatch.setattr(gforms, "submit", _boom)
    monkeypatch.setattr(kobo, "submit", _boom)
    http = types.SimpleNamespace(post=_boom)
    resp = types.SimpleNamespace(text=HTML, url=URL)
    b = Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), http, fetch=lambda u: resp,
            cache=StructCache(str(tmp_path / "f")), admins=[1])
    b.v.put(5, PROFILE)
    return b


@pytest.mark.parametrize("reply", ["لا", "تأكيد", "احفظ", "نعم؟", "", "نعمم", "اي نعم", "بدي اعدل", "cancel"])
def test_nothing_but_exact_yes_reaches_submit(guarded, reply):
    b = guarded
    b.handle(5, URL)
    # answer every question so the flow reaches the confirm gate
    for _ in range(60):
        st = b.state[5]
        if st["mode"] != "ask":
            break
        f = st["queue"][0]
        b.handle(5, "1" if f.options else "جواب")
    assert b.state[5]["mode"] == "confirm"
    b.handle(5, reply)  # any non-confirm reply must not submit (submitters raise)


def test_prefilled_link_path_has_no_network_post_at_all(guarded, tmp_path):
    b = guarded
    b.fetch = lambda u: types.SimpleNamespace(text="Sign in to your Google Account", url=URL)
    b.admin_ingest(1, URL, HTML)
    b.handle(5, URL)
    for _ in range(60):
        st = b.state[5]
        if st["mode"] != "ask":
            break
        f = st["queue"][0]
        b.handle(5, "1" if f.options else "جواب")
    out = b.handle(5, "نعم")  # even the explicit yes only yields a link, http.post would raise
    assert "https://docs.google.com/forms/d/e/" in out and "usp=pp_url" in out


def test_static_check_is_not_vacuous():
    tree = ast.parse((SRC / "flow.py").read_text())
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_submit")
    assert any(_is_submitter(c) for c in ast.walk(fn) if isinstance(c, ast.Call))


@pytest.mark.parametrize("casual", ["تمام", "ok", "اي", "تمام شكرا", "yep"])
def test_casual_acknowledgements_do_not_confirm(guarded, casual):
    b = guarded
    b.handle(5, URL)
    for _ in range(60):
        st = b.state[5]
        if st["mode"] != "ask":
            break
        f = st["queue"][0]
        b.handle(5, "1" if f.options else "جواب")
    b.handle(5, casual)
    assert b.state[5]["mode"] == "confirm"
