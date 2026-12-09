"""Kobo/Enketo module tests + offline end-to-end through the fixture server.
Everything runs against 127.0.0.1; no real form is ever contacted."""
import pathlib
import xml.etree.ElementTree as ET

import httpx
import pytest

from autofill import gforms, kobo, matcher
from tests.fixtures.server import FixtureServer

XML = (pathlib.Path(__file__).parent / "fixtures/kobo_form.xml").read_text().replace(
    "%%SUBMISSION_URL%%", "http://127.0.0.1/kobo/submission")
PROFILE = {"full_name": "علي وقاف", "phone": "0944000000",
           "institution": "مدرسة الاختبار", "residence": "حمص"}


def _form():
    return kobo.parse_form(XML, "http://127.0.0.1/kobo/demo/forms/1/form.xml")


def _by_title(form, title):
    return next(f for f in form.fields if f.title == title)


# --- URL dispatch ------------------------------------------------------------

def test_matches_kobo_urls_only():
    assert kobo.matches("https://kc.kobotoolbox.org/ali/formList")
    assert kobo.matches("https://enketo.ona.io/x/AbCdEf")
    assert kobo.matches("http://127.0.0.1/kobo/demo/forms/1/form.xml")
    assert not kobo.matches("https://docs.google.com/forms/d/e/X/viewform")
    assert not kobo.matches("https://forms.gle/abc")


# --- parsing -----------------------------------------------------------------

def test_parse_xform_fields_and_arabic_labels():
    f = _form()
    assert f.title == "استمارة تسجيل المعلمين"
    titles = [x.title for x in f.fields]
    assert titles == ["الاسم الثلاثي", "رقم الهاتف", "تاريخ الميلاد", "المحافظة",
                      "اسم المدرسة", "لغات التدريس", "لماذا ترغب بالانضمام إلى برنامج التدريب؟"]


def test_parse_kinds_required_options():
    f = _form()
    assert _by_title(f, "الاسم الثلاثي").required is True
    assert _by_title(f, "اسم المدرسة").required is False
    assert _by_title(f, "تاريخ الميلاد").kind == "date"
    gov = _by_title(f, "المحافظة")
    assert gov.kind == "radio" and gov.required
    assert gov.options == ["حمص", "حماة", "دمشق", "حلب"]
    assert _by_title(f, "لغات التدريس").kind == "checkbox"
    assert _by_title(f, "لماذا ترغب بالانضمام إلى برنامج التدريب؟").kind == "paragraph"


def test_parse_maps_entry_ids_to_refs():
    f = _form()
    gov = _by_title(f, "المحافظة")
    assert f.refs[gov.entry_id] == "/data/governorate"
    assert f.option_values[gov.entry_id]["حمص"] == "homs"
    assert f.submission_url == "http://127.0.0.1/kobo/submission"


def test_parse_rejects_non_xform():
    assert kobo.parse_form("<html><body>Enketo JS app</body></html>").fields == []
    assert kobo.parse_form("not xml at all").fields == []


# --- profile mapping (lead's matcher, unchanged) ------------------------------

def test_matcher_plan_fills_identity_leaves_content():
    f = _form()
    answers, human, missing = matcher.plan(f.fields, PROFILE)
    assert answers[_by_title(f, "الاسم الثلاثي").entry_id] == "علي وقاف"
    assert answers[_by_title(f, "رقم الهاتف").entry_id] == "0944000000"
    assert answers[_by_title(f, "المحافظة").entry_id] == "حمص"  # option matched
    assert _by_title(f, "اسم المدرسة") in missing  # school key not in this profile
    assert _by_title(f, "لماذا ترغب بالانضمام إلى برنامج التدريب؟") in human
    assert _by_title(f, "تاريخ الميلاد") in missing  # rule exists, profile has no value


# --- instance building --------------------------------------------------------

def _filled(form, **extra):
    answers, human, _ = matcher.plan(form.fields, PROFILE)
    mot = _by_title(form, "لماذا ترغب بالانضمام إلى برنامج التدريب؟")
    answers[mot.entry_id] = "أرغب بتطوير مهاراتي"
    for title, val in extra.items():
        answers[_by_title(form, title).entry_id] = val
    return kobo.build_instance(form, answers)


def test_build_instance_writes_values_not_labels():
    f = _form()
    xml = _filled(f, **{"لغات التدريس": ["عربي", "إنكليزي"]})
    root = ET.fromstring(xml)
    vals = {el.tag: (el.text or "") for el in root.iter() if len(el) == 0}
    assert vals["full_name"] == "علي وقاف"
    assert vals["governorate"] == "homs"          # XML value, not the Arabic label
    assert vals["languages"] == "ar en"           # space-joined multi-select
    assert vals["motivation"] == "أرغب بتطوير مهاراتي"
    assert vals["instanceID"].startswith("uuid:")


def test_build_instance_normalizes_dmy_dates():
    f = _form()
    xml = _filled(f, **{"تاريخ الميلاد": "16/5/2004"})
    assert "<birth_date>2004-05-16</birth_date>" in xml


def test_build_instance_rejects_unknown_option():
    f = _form()
    with pytest.raises(ValueError):
        _filled(f, **{"المحافظة": "طرطوس"})


# --- submission guard ----------------------------------------------------------

def test_submit_blocks_real_hosts():
    f = _form()
    f.submission_url = "https://kc.kobotoolbox.org/ali/submission"
    with httpx.Client() as c, pytest.raises(kobo.SubmissionBlocked):
        kobo.submit(c, f, {})


# --- offline end-to-end --------------------------------------------------------

def test_kobo_end_to_end_against_fixture_server():
    with FixtureServer() as srv, httpx.Client() as c:
        xml, resolved = kobo.fetch_form(c, srv.kobo_formlist_url)  # formList -> form.xml
        form = kobo.parse_form(xml, resolved)
        assert form.title == "استمارة تسجيل المعلمين"
        answers, human, _ = matcher.plan(form.fields, PROFILE)
        for fld in human:  # the human answers every remaining required question in chat
            if fld.required:
                answers[fld.entry_id] = "جواب المستخدم"
        assert kobo.submit(c, form, answers) is True
        (rec,) = srv.of_kind("kobo")
        payload = rec["data"]["xml_submission_file"]
        assert payload["filename"] == "submission.xml"
        assert "علي وقاف" in payload["text"]
        assert "جواب المستخدم" in payload["text"]


def test_google_fixture_end_to_end_with_lead_module():
    """Proves the Google fixture behaves like a real public form for gforms.py."""
    with FixtureServer() as srv, httpx.Client() as c:
        r = c.get(srv.google_url)
        form = gforms.parse_form(r.text, srv.google_url)
        assert not form.login_required and form.title == "مسابقة المعلم المثالي"
        assert form.fbzx == "8822119900112233445"
        answers, human, _ = matcher.plan(form.fields, PROFILE)
        assert len(answers) == 3  # name, phone, governorate (school not in this profile)
        for fld in human:
            if fld.required:
                answers[fld.entry_id] = "جواب المستخدم"
        assert gforms.submit(c, form, answers) is True
        (rec,) = srv.of_kind("google")
        assert rec["data"]["entry.101001"] == "علي وقاف"
        assert rec["data"]["entry.101003"] == "حمص"
        assert rec["data"]["fbzx"] == "8822119900112233445"
