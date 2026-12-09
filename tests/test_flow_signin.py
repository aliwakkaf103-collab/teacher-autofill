import types
from autofill.flow import Bot
from autofill.vault import Vault


def test_signin_wall_gets_specific_message_and_profile_copy(tmp_path):
    resp = types.SimpleNamespace(text="<html>Sign in to your Google Account</html>", url="https://docs.google.com/forms/d/e/X/viewform")
    b = Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), None, fetch=lambda u: resp)
    b.v.put(1, {"full_name": "علي"})
    out = b.handle(1, "https://docs.google.com/forms/d/e/X/viewform")
    assert "تسجيل الدخول" in out and "علي" in out and 1 not in b.state
