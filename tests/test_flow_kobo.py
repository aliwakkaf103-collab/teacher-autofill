"""Chat-level acceptance test for the Kobo lane: a teacher sends a Kobo link,
the bot previews auto-filled identity fields, asks the content questions,
and only submits after an explicit «نعم».

Runs now that flow.py dispatches Kobo URLs.
"""
import httpx
import pytest

from autofill.flow import Bot
from autofill.vault import Vault
from tests.fixtures.server import FixtureServer

PROFILE = {"full_name": "علي وقاف", "phone": "0944000000",
           "institution": "مدرسة الاختبار", "residence": "حمص"}


def test_kobo_link_full_chat_flow(tmp_path):
    with FixtureServer() as srv, httpx.Client() as http:
        b = Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), http)
        b.v.put(5, PROFILE)
        out = b.handle(5, srv.kobo_formlist_url)
        assert "استمارة تسجيل المعلمين" in out and "علي وقاف" in out
        assert srv.of_kind("kobo") == []  # preview must not submit
        for _ in range(30):
            st = b.state.get(5, {})
            if st.get("mode") != "ask":
                break
            f = st["queue"][0]
            out = b.handle(5, "١" if f.options else "جواب")
        assert b.state[5]["mode"] == "confirm"
        assert srv.of_kind("kobo") == []  # still nothing sent before نعم
        assert "✅" in b.handle(5, "نعم")
        (rec,) = srv.of_kind("kobo")
        sent = rec["data"]["xml_submission_file"]["text"]
        assert "علي وقاف" in sent and "جواب" in sent
        assert 5 not in b.state
