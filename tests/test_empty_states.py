from autofill.flow import Bot
from autofill.vault import Vault
import autofill.telegram as tg
from tests.test_runner_resilience import FakeHttp, upd


def bot(tmp):
    return Bot(Vault(str(tmp / "v.json"), Vault.new_key()), None)


def test_empty_profile_messages_are_clear(tmp_path):
    b = bot(tmp_path)
    for word in ("ملفي", "تعديل"):
        out = b.handle(1, word)
        assert "ما عندك ملف" in out and "«تسجيل»" in out
    assert "اكتب «تسجيل»" in b.handle(1, "مرحبا")


def test_profile_unreadable_after_key_rotation_behaves_as_empty(tmp_path):
    old = bot(tmp_path); old.v.put(1, {"full_name": "x"})
    new = Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), None)  # rotated VAULT_KEY
    assert "ما عندك ملف" in new.handle(1, "ملفي")
    assert "ما عندك ملف" in new.handle(1, "تعديل")
    assert new.v.get(1) == {}
    new.v.put(1, {"full_name": "y"})  # re-registration overwrites the stale record
    assert new.v.get(1) == {"full_name": "y"}


def test_runner_replies_with_error_instead_of_silence(tmp_path):
    class B:
        outbox = []
        def handle(self, uid, text): raise RuntimeError("x")
    h = FakeHttp([{"result": [upd(1, "ملفي")]}])
    tg.run(B(), h, "api", "tok", [1], offset_path=str(tmp_path / "o"), sleep=lambda s: None, max_polls=1)
    assert h.sent and "خطأ مؤقت" in h.sent[0]["text"]
