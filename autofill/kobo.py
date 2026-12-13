"""KoboToolbox / Enketo (ODK XForms): read a form's XForm XML, fill it from a
stored profile, and submit over HTTP (OpenRosa submission).

Mirrors the gforms.py interface so flow.Bot can dispatch by URL pattern:

    matches(url)                      -> True if a URL looks like Kobo/Enketo
    parse_form(xml_text, form_url="") -> KoboForm (a gforms.Form subclass)
    build_payload(form, answers)      -> not used; Kobo submits XML, see build_instance
    build_instance(form, answers)     -> filled submission XML (str)
    submit(client, form, answers, allow_real=False) -> bool

Safety: submit() REFUSES any submission URL whose host is not loopback
(127.0.0.1 / localhost / ::1) unless allow_real=True is passed explicitly.
Tests and fixtures never need allow_real.

Field mapping notes:
  * Field.entry_id is a synthetic sequential int (Google has entry.<n>, Kobo has
    ref paths). KoboForm.refs maps entry_id -> XForm ref ("/data/full_name").
  * Field.options holds display LABELS (Arabic), so matcher.match_option and
    flow.Bot's numbered-option prompts work unchanged. KoboForm.option_values
    maps entry_id -> {label: XML value}; build_instance writes values, never
    labels, into the instance.
  * matcher.plan() works as-is on the returned fields.

Known gaps (phase 2): Enketo web-app URLs (JS-only pages) need the Enketo API,
repeats are parsed but flagged Field-level and never auto-filled, uploads
(binary) are listed but never auto-filled.
"""
from __future__ import annotations

import re
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from urllib.parse import urlparse

from .gforms import Field, Form
from .matcher import match_option

# --- namespace handling -----------------------------------------------------
# We walk by local name so forms with unusual prefixes still parse.
for _p, _u in (("", "http://www.w3.org/2002/xforms"),
               ("h", "http://www.w3.org/1999/xhtml"),
               ("jr", "http://openrosa.org/javarosa"),
               ("orx", "http://openrosa.org/xforms"),
               ("xsd", "http://www.w3.org/2001/XMLSchema")):
    try:
        ET.register_namespace(_p, _u)
    except ValueError:  # prefix already taken in this process
        pass

_ITEXT = re.compile(r"jr:itext\(['\"]([^'\"]+)['\"]\)")
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}
_URL_HINTS = ("kobo", "enketo", "ona.io", "/formlist", "form.xml", "/submission")

_BIND_TO_KIND = {"date": "date", "time": "time", "dateTime": "paragraph",
                 "int": "short", "decimal": "short", "string": "short",
                 "boolean": "short", "geopoint": "short"}
_CTRL_TO_KIND = {"input": None, "textarea": "paragraph", "select1": "radio",
                 "select": "checkbox", "upload": "upload", "trigger": "ack",
                 "range": "short"}


class SubmissionBlocked(RuntimeError):
    """Raised when submit() is asked to POST to a non-fixture host."""


@dataclass
class KoboForm(Form):
    instance_xml: str = ""
    submission_url: str = ""
    refs: dict = field(default_factory=dict)          # entry_id -> "/data/field"
    option_values: dict = field(default_factory=dict)  # entry_id -> {label: value}
    version: str = ""
    option_items: dict = field(default_factory=dict)  # entry_id -> [(label, value, attrs)]
    cascade: dict = field(default_factory=dict)       # entry_id -> (child_tag, parent_entry_id)
    view_url: str = ""  # the public web-form URL the teacher opens (Enketo)
    repeat_ids: set = field(default_factory=set)  # entry ids inside a repeat group (one record is filled)


def matches(url: str) -> bool:
    u = (url or "").lower()
    return any(h in u for h in _URL_HINTS)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _first(root, name):
    for el in root.iter():
        if _local(el.tag) == name:
            return el
    return None


_TAGS = re.compile(r"<[^>]+>")


def _clean(s: str) -> str:
    """itext labels often embed markup (<h1>..</h1>, <br>); keep the words."""
    return re.sub(r"\s+", " ", _TAGS.sub(" ", s)).strip()


def _text(el) -> str:
    return _clean("".join(el.itertext())) if el is not None else ""


def _label_of(control, resolve) -> str:
    for ch in control:
        if _local(ch.tag) == "label":
            ref = ch.get("ref", "")
            m = _ITEXT.search(ref)
            if m:
                return resolve(m.group(1))
            t = _text(ch)
            if t:
                return t
    return ""


def _hint_of(control, resolve) -> str:
    for ch in control:
        if _local(ch.tag) == "hint":
            ref = ch.get("ref", "")
            m = _ITEXT.search(ref)
            return resolve(m.group(1)) if m else _text(ch)
    return ""


def _translations(model):
    """-> ({lang: {text_id: value}}, preferred_lang)"""
    itext = _first(model, "itext")
    langs, default = {}, None
    if itext is not None:
        for tr in itext:
            if _local(tr.tag) != "translation":
                continue
            lang = tr.get("lang", "")
            if tr.get("default", "").startswith("true"):
                default = lang
            table = {}
            for txt in tr:
                if _local(txt.tag) != "text":
                    continue
                val = _first(txt, "value")
                table[txt.get("id", "")] = _text(val)
            langs[lang] = table
    if not langs:
        return {}, None
    for lang in langs:  # Arabic first for this audience
        if "ar" in lang.lower():
            return langs, lang
    return langs, (default or next(iter(langs)))


def parse_form(xml_text: str, form_url: str = "") -> KoboForm:
    """Parse XForm XML (or a formList document) into a KoboForm.

    Returns an empty KoboForm (fields=[]) when the text is not XForm XML, e.g.
    an Enketo JS page; flow.Bot already reports empty forms as unsupported.
    """
    empty = KoboForm("", form_url, [])
    try:
        root = ET.fromstring(xml_text.strip())
    except ET.ParseError:
        return empty
    if _local(root.tag) in ("xforms", "formList"):  # formList: caller should fetch_form()
        return empty
    model = _first(root, "model")
    if model is None:
        return empty

    title = _text(_first(root, "title"))
    langs, pref = _translations(model)

    def resolve(text_id: str) -> str:
        if pref and text_id in langs.get(pref, {}):
            return langs[pref][text_id]
        for table in langs.values():
            if text_id in table:
                return table[text_id]
        return text_id.rsplit("/", 1)[-1].replace(":label", "").replace("_", " ")

    instance = _first(model, "instance")
    instance_xml = ""
    if instance is not None and len(instance):
        data_root = instance[0]
        for el in data_root.iter():  # strip the inherited XForms namespace so
            el.tag = _local(el.tag)  # refs match literally and submission XML
        data_root.attrib.pop(        # looks like a normal Kobo submission
            "{http://www.w3.org/2000/xmlns/}xmlns", None)
        instance_xml = ET.tostring(data_root, encoding="unicode")

    binds = {}
    for el in model.iter():
        if _local(el.tag) == "bind" and el.get("nodeset"):
            binds[el.get("nodeset")] = el.attrib

    sub = _first(model, "submission")
    submission_url = sub.get("action", "") if sub is not None else ""

    form = KoboForm(title, submission_url or form_url, [],
                    instance_xml=instance_xml, submission_url=submission_url)

    body = _first(root, "body")
    if body is None:
        return form
    eid = 0

    def walk(parent, in_repeat=False):
        nonlocal eid
        for el in parent:
            tag = _local(el.tag)
            if tag == "group":
                walk(el, in_repeat)
            elif tag == "repeat":
                walk(el, True)
            elif tag in _CTRL_TO_KIND:
                ref = el.get("ref", "")
                if not ref:
                    continue
                bind = binds.get(ref, {})
                kind = _CTRL_TO_KIND[tag] or _BIND_TO_KIND.get(bind.get("type", "string"), "short")
                required = bind.get("required", "") in ("true()", "1", "true")
                label = _label_of(el, resolve) or ref.rsplit("/", 1)[-1]
                options, values = [], {}
                if tag in ("select1", "select"):
                    for item in el:
                        if _local(item.tag) != "item":
                            continue
                        olabel = _label_of(item, resolve)
                        ovalue = _text(_first(item, "value"))
                        if olabel or ovalue:
                            options.append(olabel or ovalue)
                            values[olabel or ovalue] = ovalue
                eid += 1
                if in_repeat:
                    kind = "repeat"  # surfaced to the human, never auto-filled
                form.fields.append(Field(label, kind, eid, required, options))
                form.refs[eid] = ref
                if values:
                    form.option_values[eid] = values
    walk(body)
    return form


def fetch_form(client, url: str) -> tuple[str, str]:
    """Fetch XForm XML, following a formList to its first downloadUrl.
    Returns (xml_text, resolved_url). Raises ValueError if no form found."""
    r = client.get(url, follow_redirects=True,
                   headers={"X-OpenRosa-Version": "1.0"})
    text = r.text
    try:
        root = ET.fromstring(text.strip())
    except ET.ParseError:
        return text, str(r.url)
    if _local(root.tag) in ("xforms", "formList"):
        for el in root.iter():
            if _local(el.tag) == "downloadUrl" and el.text:
                return fetch_form(client, el.text.strip())
        raise ValueError("formList has no downloadUrl")
    return text, str(r.url)


_DATE_DMY = re.compile(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})$")


def cascade_options(form: KoboForm, eid: int, answers: dict) -> list[tuple[str, str]]:
    """(label, xml value) choices for a select, narrowed by its parent's answer when the form cascades."""
    items = form.option_items.get(eid)
    if not items:
        return [(l, v) for l, v in form.option_values.get(eid, {}).items()]
    if eid in form.cascade:
        child, parent = form.cascade[eid]
        pans = answers.get(parent)
        pmap = form.option_values.get(parent, {})
        pval = pmap.get(pans) if isinstance(pans, str) else None
        if pval is None and isinstance(pans, str):
            lab = match_option(pans, list(pmap))
            pval = pmap.get(lab) if lab else None
        if pval is None:
            return []  # parent not answered yet: nothing is valid
        return [(l, v) for l, v, a in items if a.get(child) == pval]
    return [(l, v) for l, v, _ in items]


def _norm_value(field: Field, form: KoboForm, value, answers=None):
    """Convert a chat/matcher answer into an XML-safe value."""
    if field.entry_id in form.option_values:
        mapping = dict(cascade_options(form, field.entry_id, answers or {})) if field.entry_id in form.cascade \
            else form.option_values[field.entry_id]
        vals = value if isinstance(value, list) else [value]
        out = []
        for v in vals:
            label = match_option(str(v), list(mapping)) or str(v)
            if label not in mapping:
                raise ValueError(f"option not in form: {v!r} for {field.title!r}")
            out.append(mapping[label])
        return " ".join(out) if field.kind == "checkbox" else out[0]
    if isinstance(value, list):
        return " ".join(str(v) for v in value)
    if field.kind == "date":
        m = _DATE_DMY.match(str(value).strip())
        if m:  # teachers write 31/12/1999; ODK wants 1999-12-31
            d, mo, y = m.groups()
            return f"{y}-{int(mo):02d}-{int(d):02d}"
    return str(value)


def build_instance(form: KoboForm, answers: dict) -> str:
    """Fill the form's instance template with answers {entry_id: value}."""
    if not form.instance_xml:
        raise ValueError("form has no instance template")
    root = ET.fromstring(form.instance_xml)
    by_ref = {}
    for eid, value in answers.items():
        fld = next((f for f in form.fields if f.entry_id == eid), None)
        ref = form.refs.get(eid)
        if fld is None or ref is None or fld.kind in ("upload", "ack", "repeat"):
            continue
        by_ref[ref] = _norm_value(fld, form, value, answers)

    def fill(el, path):
        here = f"{path}/{_local(el.tag)}"
        if here in by_ref and len(el) == 0:
            el.text = by_ref[here]
        for ch in el:
            fill(ch, here)
    fill(root, "")

    for el in root.iter():  # OpenRosa expects a fresh instanceID
        if _local(el.tag) == "instanceID" and not (el.text or "").strip():
            el.text = f"uuid:{uuid.uuid4()}"
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")


def submit(client, form: KoboForm, answers, allow_real: bool = False) -> bool:
    """OpenRosa multipart submission. Caller must have explicit user confirmation.

    Refuses non-loopback submission URLs unless allow_real=True: tests and
    fixtures only ever POST to 127.0.0.1.
    """
    url = form.submission_url or form.action_url
    if not url:
        raise ValueError("form declares no submission URL")
    host = (urlparse(url).hostname or "").lower()
    if host not in _LOOPBACK and not allow_real:
        raise SubmissionBlocked(
            f"refusing to submit to non-fixture host {host!r}; pass allow_real=True only for a user-confirmed real submission")
    xml = build_instance(form, answers)
    r = client.post(
        url,
        files={"xml_submission_file": ("submission.xml", xml, "text/xml")},
        headers={"X-OpenRosa-Version": "1.0"},
        follow_redirects=True,
    )
    # OpenRosa requires an XML receipt with HTTP 201 or 202; a 200 is not acceptance.
    if r.status_code not in (201, 202):
        return False
    try:
        receipt = ET.fromstring(r.text)
    except ET.ParseError:
        return False
    ns = "{http://openrosa.org/http/response}"
    if receipt.tag != ns + "OpenRosaResponse":
        return False
    messages = receipt.findall(ns + "message")
    return all(m.get("nature", "") in ("", "submit_success") for m in messages)
