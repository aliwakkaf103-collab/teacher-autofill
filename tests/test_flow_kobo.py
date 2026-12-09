import httpx
from autofill.flow import Bot
from autofill.vault import Vault
from tests.fixtures.server import FixtureServer

PROFILE = {"full_name": "علي وقاف", "phone": "0944000000", "institution": "مدرسة", "residence": "حمص"}


def test_kobo_end_to_end_through_chat(tmp_path):
    with FixtureServer() as srv, httpx.Client() as http:
        b = Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), http)
        b.v.put(7, PROFILE)
        b.handle(7, srv.kobo_formlist_url)
        assert b.state[7]["mode"] in ("ask", "confirm")
        for _ in range(30):
            st = b.state[7]
            if st["mode"] != "ask":
                break
            f = st["queue"][0]
            b.handle(7, "1" if f.options else ("2000-01-01" if f.kind == "date" else "جواب"))
        assert b.state[7]["mode"] == "confirm"
        assert "✅" in b.handle(7, "نعم")
        posts = [p for k in ("kobo", "kobo_submit", "submission") for p in srv.of_kind(k)]
        assert len(posts) == 1
