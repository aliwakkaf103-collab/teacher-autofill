import pathlib, types, subprocess, shutil, pytest
from email.message import EmailMessage
from autofill import ingest
from autofill.flow import Bot
from autofill.structcache import StructCache
from autofill.vault import Vault

HTML = (pathlib.Path(__file__).parent / "fixtures/competition_form.html").read_text()
URL = "https://docs.google.com/forms/d/e/1FAIpQLSdbFRciM5qoVEC7BwXl7PFtOjRpjJFu0ijupyiMIgMok4nq3Q/viewform"


def mhtml(html):
    import quopri
    body = quopri.encodestring(html.encode("utf-8")).decode("ascii")
    return ("From: <Saved by Chrome>\r\nSubject: form\r\nMIME-Version: 1.0\r\n"
            "Content-Type: multipart/related; boundary=\"B\"; type=\"text/html\"\r\n\r\n"
            "--B\r\nContent-Type: text/html; charset=utf-8\r\nContent-Transfer-Encoding: quoted-printable\r\n"
            "Content-Location: https://docs.google.com/forms/x\r\n\r\n" + body +
            "\r\n--B\r\nContent-Type: text/css\r\nContent-Location: a.css\r\n\r\nbody{}\r\n--B--\r\n").encode()


def bot(tmp):
    return Bot(Vault(str(tmp / "v.json"), Vault.new_key()), None, cache=StructCache(str(tmp / "f")), admins=[1])


def test_mhtml_roundtrip(tmp_path):
    data = mhtml(HTML)
    assert ingest.kind_of("page.mhtml", data) == "mhtml"
    out = bot(tmp_path).admin_ingest_file(1, URL, "page.mhtml", data)
    assert "تمت إضافة" in out


def test_plain_html_and_mht_detected_by_content(tmp_path):
    assert ingest.kind_of("x", HTML.encode()) == "html"
    assert ingest.kind_of("x", mhtml(HTML)) == "mhtml"
    assert "تمت إضافة" in bot(tmp_path).admin_ingest_file(1, URL, "f.html", HTML.encode())


def test_non_admin_refused(tmp_path):
    assert bot(tmp_path).admin_ingest_file(2, URL, "f.html", HTML.encode()) == "غير مسموح."


@pytest.mark.skipif(not shutil.which("pdftotext") or not shutil.which("soffice"), reason="no pdf tools")
def test_pdf_labels_only(tmp_path):
    p = tmp_path / "a.html"; p.write_text("<p>الاسم الثلاثي *</p><p>رقم الهاتف</p>")
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(tmp_path), str(p)], capture_output=True, timeout=60)
    out = bot(tmp_path).admin_ingest_file(1, URL, "a.pdf", (tmp_path / "a.pdf").read_bytes())
    assert "عناوين" in out


def test_file_without_caption_asks_for_url_then_ingests(tmp_path):
    b = bot(tmp_path)
    page = HTML.replace("https://docs.google.com/forms/d/e/", "https://x.invalid/")  # no self-URL inside
    out = b.admin_ingest_file(1, "", "p.html", page.encode())
    assert "رابط النموذج" in out and 1 in b.pending_file
    assert "تمت إضافة" in b.handle(1, URL)
    assert 1 not in b.pending_file


def test_caption_missing_but_page_names_its_form(tmp_path):
    b = bot(tmp_path)
    page = HTML + f"<link rel='canonical' href='{URL}'>"
    assert "تمت إضافة" in b.admin_ingest_file(1, "", "p.html", page.encode())


def test_pending_file_can_be_cancelled_and_non_admin_cannot_use_it(tmp_path):
    b = bot(tmp_path)
    b.admin_ingest_file(1, "", "p.html", HTML.replace("docs.google.com/forms/d/e/", "x.invalid/").encode())
    assert b.handle(2, URL) != ""  # other user: ordinary flow, pending untouched
    assert 1 in b.pending_file
    assert "أُلغي" in b.handle(1, "لا")
