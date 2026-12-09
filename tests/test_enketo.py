"""Enketo web-app URL support: parse transformed form HTML + model, fill, submit.
All tests run against FixtureServer on 127.0.0.1; no real host is contacted."""
import pathlib
import xml.etree.ElementTree as ET

import httpx
import pytest

from autofill import enketo, kobo, matcher
from tests.fixtures.server import FixtureServer

FIX = pathlib.Path(__file__).parent / "fixtures"
FORM_HTML = (FIX / "enketo_form.html").read_text()
MODEL_XML = (FIX / "enketo_model.xml").read_text()
PROFILE = {"full_name": "علي وقاف", "phone": "0944000000",
           "institution": "مدرسة الاختبار", "residence": "حمص"}


def _form():
    return enketo.parse_form(FORM_HTML, MODEL_XML, "http://127.0.0.1/enketo/x/FxT3sT1d")


def _by_title(form, title):
    return next(f for f in form.fields if f.title == title)


# --- URL handling --------------------------------------------------------------

def test_matches_enketo_webform_urls():
    assert enketo.matches("https://ee.kobotoolbox.org/x/4gTc52hb")
    assert enketo.matches("https://enketo.ona.io/x/AbCdEf")
    assert enketo.matches("https://ee.kobotoolbox.org/single/4gTc52hb")
    assert enketo.matches("https://ee.kobotoolbox.org/preview/::abcd")
    assert not enketo.matches("https://kc.kobotoolbox.org/ali/formList")
    assert not enketo.matches("https://docs.google.com/forms/d/e/X/viewform")
    # dispatch order matters: enketo links also match kobo's broad pattern
    assert kobo.matches("https://ee.kobotoolbox.org/x/4gTc52hb")
    assert enketo.enketo_id("https://ee.kobotoolbox.org/x/4gTc52hb") == "4gTc52hb"


# --- parsing -------------------------------------------------------------------

def test_parse_fields_arabic_preferred():
    f = _form()
    assert f.title == "استمارة تسجيل المعلمين"
    titles = [x.title for x in f.fields]
    assert titles == ["الاسم الثلاثي", "رقم الهاتف", "تاريخ الميلاد", "المحافظة",
                      "اسم المدرسة", "المؤهل العلمي", "لغات التدريس",
                      "لماذا ترغب بالانضمام إلى برنامج التدريب؟"]


def test_parse_kinds_required_options():
    f = _form()
    assert _by_title(f, "الاسم الثلاثي").required is True
    assert _by_title(f, "تاريخ الميلاد").kind == "date"
    assert _by_title(f, "اسم المدرسة").required is False
    gov = _by_title(f, "المحافظة")
    assert gov.kind == "radio" and gov.required
    assert gov.options == ["حمص", "حماة", "دمشق", "حلب"]
    assert f.option_values[gov.entry_id]["حمص"] == "homs"
    edu = _by_title(f, "المؤهل العلمي")
    assert edu.kind == "dropdown"
    assert edu.options == ["معهد متوسط", "إجازة جامعية", "دراسات عليا"]  # no "..." placeholder
    assert f.option_values[edu.entry_id]["إجازة جامعية"] == "bachelor"
    assert _by_title(f, "لغات التدريس").kind == "checkbox"
    assert _by_title(f, "لماذا ترغب بالانضمام إلى برنامج التدريب؟").kind == "paragraph"


def test_parse_skips_preload_and_sets_submission_url():
    f = _form()
    assert all("instanceID" not in r for r in f.refs.values())
    assert f.submission_url == "http://127.0.0.1/submission/FxT3sT1d"
    assert 'id="teacher_registration"' in f.instance_xml


def test_matcher_plan_on_enketo_form():
    f = _form()
    answers, human, missing = matcher.plan(f.fields, PROFILE)
    assert answers[_by_title(f, "الاسم الثلاثي").entry_id] == "علي وقاف"
    assert answers[_by_title(f, "المحافظة").entry_id] == "حمص"
    assert _by_title(f, "لماذا ترغب بالانضمام إلى برنامج التدريب؟") in human


# --- instance building + guard ---------------------------------------------------

def test_build_instance_via_kobo():
    f = _form()
    answers, human, _ = matcher.plan(f.fields, PROFILE)
    answers[_by_title(f, "لماذا ترغب بالانضمام إلى برنامج التدريب؟").entry_id] = "أحب التعليم"
    answers[_by_title(f, "لغات التدريس").entry_id] = ["عربي", "فرنسي"]
    xml = kobo.build_instance(f, answers)
    root = ET.fromstring(xml)
    vals = {el.tag: (el.text or "") for el in root.iter() if len(el) == 0}
    assert vals["full_name"] == "علي وقاف"
    assert vals["governorate"] == "homs"
    assert vals["languages"] == "ar fr"
    assert vals["motivation"] == "أحب التعليم"
    assert vals["instanceID"].startswith("uuid:")


def test_submit_blocks_real_enketo_host():
    f = _form()
    f.submission_url = "https://ee.kobotoolbox.org/submission/4gTc52hb"
    with httpx.Client() as c, pytest.raises(kobo.SubmissionBlocked):
        enketo.submit(c, f, {})


# --- offline end-to-end -----------------------------------------------------------

def test_enketo_end_to_end_against_fixture_server():
    with FixtureServer() as srv, httpx.Client() as c:
        form_html, model_xml, resolved = enketo.fetch_form(c, srv.enketo_url)
        form = enketo.parse_form(form_html, model_xml, resolved)
        assert form.title == "استمارة تسجيل المعلمين"
        answers, human, _ = matcher.plan(form.fields, PROFILE)
        for fld in human:
            if fld.required:
                answers[fld.entry_id] = "جواب المستخدم"
        assert enketo.submit(c, form, answers) is True
        (rec,) = srv.of_kind("enketo")
        payload = rec["data"]["xml_submission_file"]
        assert payload["filename"] == "submission.xml"
        assert "علي وقاف" in payload["text"]
        assert "جواب المستخدم" in payload["text"]
