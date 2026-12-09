import pathlib, types
from urllib.parse import urlparse, parse_qs
from autofill import gforms, prefill
from autofill.flow import Bot
from autofill.structcache import StructCache
from autofill.vault import Vault

HTML = (pathlib.Path(__file__).parent / "fixtures/competition_form.html").read_text()
FID = "1FAIpQLSdbFRciM5qoVEC7BwXl7PFtOjRpjJFu0ijupyiMIgMok4nq3Q"
URL = f"https://docs.google.com/forms/d/e/{FID}/viewform"
GATED = types.SimpleNamespace(text="<html>Sign in to your Google Account</html>", url=URL, status_code=401)
PROFILE = {"full_name": "علي وقاف", "phone": "0944000000", "institution": "مدرسة الاختبار", "residence": "حمص"}
ADMIN = 99


def _bot(tmp_path):
    http = types.SimpleNamespace(post=lambda *a, **k: 1 / 0)  # any POST fails the test
    b = Bot(Vault(str(tmp_path / "v.json"), Vault.new_key()), http, fetch=lambda u: GATED,
            cache=StructCache(str(tmp_path / "forms")), admins=[ADMIN])
    b.v.put(5, PROFILE)
    return b


def test_form_id_extraction():
    assert gforms.form_id(URL) == FID
    assert gforms.form_id("https://forms.gle/abc") == ""


def test_unscouted_form_queues_request_and_notifies_admin_once(tmp_path):
    b = _bot(tmp_path)
    out = b.handle(5, URL)
    assert "الإدارة" in out and 5 not in b.state
    assert len(b.outbox) == 1 and b.outbox[0][0] == ADMIN and FID in b.outbox[0][1]
    b.handle(6, URL) if b.v.get(6) else None
    b.handle(5, URL)
    assert len(b.outbox) == 1  # same form id, no second admin ping
    assert b.cache.pending_ids() == [FID]


def test_only_admin_can_ingest(tmp_path):
    b = _bot(tmp_path)
    assert b.admin_ingest(5, URL, HTML) == "غير مسموح."
    assert b.cache.get(FID) is None
    assert "رابط" in b.admin_ingest(ADMIN, "no url here", HTML)
    assert "ما قدرت" in b.admin_ingest(ADMIN, URL, "<html>nothing</html>")


def test_scout_then_prefilled_link_never_posts(tmp_path):
    b = _bot(tmp_path)
    b.handle(5, URL)
    b.outbox.clear()
    assert "تمت إضافة" in b.admin_ingest(ADMIN, URL, HTML)
    assert b.outbox and b.outbox[0][0] == 5 and b.cache.pending_ids() == []
    out = b.handle(5, URL)
    assert "سأعبّي" in out and "علي وقاف" in out and b.state[5]["form"].prefill_only
    for _ in range(40):
        st = b.state[5]
        if st["mode"] != "ask":
            break
        f = st["queue"][0]
        b.handle(5, "1" if f.options else "جواب")
    reply = b.handle(5, "نعم")
    link = next(w for w in reply.split() if w.startswith("https://docs.google.com"))
    q = parse_qs(urlparse(link).query)
    assert q["usp"] == ["pp_url"] and link.startswith(f"https://docs.google.com/forms/d/e/{FID}/viewform?")
    assert ["علي وقاف"] in [v for k, v in q.items() if k.startswith("entry.")]
    assert 5 not in b.state


def test_cache_holds_structure_only(tmp_path):
    c = StructCache(str(tmp_path / "c"))
    c.put(FID, gforms.parse_form(HTML, URL))
    raw = (tmp_path / "c" / f"form_{FID}.json").read_text()
    assert "fbzx" not in raw and "علي وقاف" not in raw
    assert c.get(FID).prefill_only and len(c.get(FID).fields) > 4


def test_prefill_checkbox_repeats_and_encodes():
    f = gforms.Form("t", "", [gforms.Field("x", "checkbox", 7, False, ["a b", "c"])])
    link = prefill.build_link("ID123456789012345", f, {7: ["a b", "c"]})
    assert link.count("entry.7=") == 2 and "a%20b" in link
