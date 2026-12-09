"""Enketo web-app URLs (ee.kobotoolbox.org/x/..., enketo.ona.io/x/...): read a
launched webform anonymously and fill it from a stored profile.

These URLs serve a JS shell, not the form. The browser app itself loads the
form anonymously, and this module speaks the same two endpoints that app uses
(verified against the enketo-express client bundle served by
ee.kobotoolbox.org, Dec 2026):

    POST {base}/transform/xform/{enketo_id}
        Accept: application/json, empty urlencoded body
        -> {"form": <transformed HTML>, "model": <XForms model XML>, ...}
        (the HTML carries labels in every language, data-required flags and
        option values; the model carries the instance template)

    POST {base}/submission/{enketo_id}
        OpenRosa multipart with xml_submission_file, X-OpenRosa-Version: 1.0

Interface mirrors gforms.py/kobo.py so flow.Bot dispatches the same way.
IMPORTANT for flow.py: check enketo.matches(url) BEFORE kobo.matches(url) -
an ee.kobotoolbox.org link contains "kobo" and matches both.

    matches(url)                            -> bool
    fetch_form(client, url)                 -> (form_html, model_xml, url)
    parse_form(form_html, model_xml, url)   -> KoboForm (from kobo.py)
    submit(client, form, answers, ...)      -> bool (delegates to kobo.submit)

Submission safety inherits kobo.submit's loopback-only guard.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urlparse

from . import kobo
from .gforms import Field
from .kobo import KoboForm

_URL_RE = re.compile(
    r"^https?://[^/]+/(?:[a-z-]+/)?(?:x|single|single/once|preview|edit|view)/(?P<id>[A-Za-z0-9:]+)/?$")
_CTRL_KIND = {"select": "dropdown", "textarea": "paragraph"}


def matches(url: str) -> bool:
    return bool(_URL_RE.match(url or ""))


def enketo_id(url: str) -> str:
    m = _URL_RE.match(url or "")
    return m.group("id") if m else ""


def _base(url: str) -> str:
    u = urlparse(url)
    return f"{u.scheme}://{u.netloc}"


def fetch_form(client, url: str) -> tuple[str, str, str]:
    """Load the launched webform exactly like the Enketo web app does.
    Returns (form_html, model_xml, resolved_url)."""
    eid = enketo_id(url)
    if not eid:
        raise ValueError(f"not an enketo webform URL: {url!r}")
    r = client.post(
        f"{_base(url)}/transform/xform/{eid}",
        headers={"Accept": "application/json",
                 "Content-Type": "application/x-www-form-urlencoded",
                 "X-OpenRosa-Version": "1.0"},
        content="",
    )
    r.raise_for_status()
    data = r.json()
    if not data.get("form") or not data.get("model"):
        raise ValueError("transform response missing form/model")
    return data["form"], data["model"], url


class _Q:
    """One question being assembled from the transformed HTML."""

    def __init__(self):
        self.labels = []        # [(lang, text, active)]
        self.required = False
        self.control = None     # (tag, attrs) for input/select/textarea
        self.options = []       # [{"value": str, "labels": [(lang, text, active)]}]
        self.repeat = False
        self.itemset = ""       # instance id of an itemset select, e.g. "l_gender"
        self.items_path = ""
        self.item_labels = []   # [(itext_id, lang, text, active)] for itemset options
        self._capid = ""
        self._cap = None        # ("label", lang, active) while capturing label text
        self._capbuf = []


class _Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.questions: list[_Q] = []
        self._stack = []        # (tag, element_q_or_None, classes)
        self._q: _Q | None = None
        self._title_depth = -1
        self._caplang = None
        self._in_option = False

    # -- helpers -------------------------------------------------------------
    @staticmethod
    def _cls(attrs):
        return dict(attrs).get("class", "")

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class", "")
        q_el = None
        if tag in ("label", "fieldset") and "question" in cls.split():
            self._q = _Q()
            self._q.repeat = any("or-repeat" in c for _, _, c in self._stack)
            q_el = self._q
        if tag == "h3" and a.get("id") == "form-title":
            self._title_depth = len(self._stack)
        if self._q is not None:
            if tag == "span" and "question-label" in cls.split():
                self._q._cap = ("label", a.get("lang", ""), "active" in cls.split())
                self._q._capbuf = []
            elif tag == "span" and "option-label" in cls.split() and self._q.itemset:
                self._q._cap = ("itemopt", a.get("lang", ""), "active" in cls.split())
                self._q._capid = a.get("data-itext-id", "")
                self._q._capbuf = []
            elif tag == "span" and "option-label" in cls.split() and self._q.options:
                self._q._cap = ("option", a.get("lang", ""), "active" in cls.split())
                self._q._capbuf = []
            elif tag == "span" and "required" in cls.split():
                self._q.required = True
            elif tag in ("input", "select", "textarea", "option", "label") and re.search(r"instance\('([^']+)'\)", a.get("data-items-path", "")):
                self._q.itemset = re.search(r"instance\('([^']+)'\)", a["data-items-path"]).group(1)
                self._q.items_path = a["data-items-path"]
            elif tag in ("input", "select", "textarea"):
                name = a.get("name") or a.get("data-name") or ""
                if name.startswith("/"):
                    kind = tag
                    if tag == "input" and a.get("type") in ("radio", "checkbox"):
                        kind = a.get("type")
                        self._q.options.append({"value": a.get("value", ""), "labels": []})
                    elif self._q.control is None:
                        self._q.control = (kind, a)
                    if a.get("data-required", "") in ("true()", "true", "1"):
                        self._q.required = True
                    if kind in ("radio", "checkbox") and self._q.control is None:
                        self._q.control = (kind, a)
            elif tag == "option" and self._q.control and self._q.control[0] == "select":
                self._q.options.append({"value": a.get("value", ""), "labels": []})
                self._q._cap = ("option", "", True)
                self._q._capbuf = []
        if tag not in ("input", "br", "img", "meta", "link", "hr"):
            self._stack.append((tag, q_el, cls.split()))

    def handle_startendtag(self, tag, attrs):  # XHTML-style <input/>
        if tag in ("input", "br", "img", "meta", "link", "hr"):
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag == "h3":
            self._title_depth = -1
        # a closing span/option/label ends any text capture in progress
        if self._q is not None and self._q._cap is not None and \
                (tag == "span" or (tag in ("option", "label") and self._q._cap[0] == "option")):
            self._flush_cap()
        # pop to the matching open element (tolerant of bad nesting)
        popped = []
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                popped = self._stack[i:]
                del self._stack[i:]
                break
        for _, q_el, _ in popped:
            if q_el is not None and q_el is self._q:
                self._flush_cap()
                self.questions.append(self._q)
                self._q = None

    def handle_data(self, data):
        if self._title_depth >= 0:
            self.title += data
        if self._q is not None and self._q._cap is not None:
            self._q._capbuf.append(data)

    def _flush_cap(self):
        q = self._q
        if q is None or q._cap is None:
            return
        kind, lang, active = q._cap
        text = kobo._clean(" ".join(q._capbuf))
        if kind == "itemopt":
            q.item_labels.append((q._capid, lang, text, active))
        elif kind == "label":
            q.labels.append((lang, text, active))
        elif q.options:
            q.options[-1]["labels"].append((lang, text, active))
        q._cap, q._capbuf = None, []


def _pick(candidates, prefer=("ar",)):
    """candidates: [(lang, text, active)] -> best text."""
    if not candidates:
        return ""
    for pref in prefer:
        for lang, text, _ in candidates:
            if lang.lower().startswith(pref) and text:
                return text
    for lang, text, active in candidates:
        if active and text:
            return text
    return next((t for _, t, _ in candidates if t), "")


_TYPE_KIND = {"date": "date", "time": "time", "dateTime": "paragraph",
              "int": "short", "decimal": "short", "string": "short",
              "binary": "upload"}


def parse_form(form_html: str, model_xml: str, form_url: str = "") -> KoboForm:
    """Parse a transform/xform response (form HTML + model XML) into a KoboForm."""
    p = _Parser()
    p.feed(form_html)
    p.close()

    instance_xml = ""
    itemsets: dict = {}   # instance id -> {itextId: value}
    try:
        model = ET.fromstring(model_xml.strip())
        for inst in model:
            if kobo._local(inst.tag) == "instance" and inst.get("id"):
                m_ = {}
                for item in inst.iter():
                    if kobo._local(item.tag) == "item":
                        kids = {kobo._local(c.tag): (c.text or "") for c in item}
                        if kids.get("itextId"):
                            m_[kids["itextId"]] = (kids.get("name", ""), {k: v for k, v in kids.items() if k not in ("itextId", "name")})
                itemsets[inst.get("id")] = m_
        for inst in model:
            if kobo._local(inst.tag) == "instance" and not inst.get("id") and len(inst):
                data_root = inst[0]
                for el in data_root.iter():
                    el.tag = kobo._local(el.tag)
                    for k in [k for k in el.attrib if k.lower().endswith("template")]:
                        del el.attrib[k]  # a submitted record is not a repeat template
                instance_xml = ET.tostring(data_root, encoding="unicode")
                break
    except ET.ParseError:
        pass

    eid = enketo_id(form_url)
    submission_url = f"{_base(form_url)}/submission/{eid}" if eid else ""
    form = KoboForm(kobo._clean(p.title), submission_url or form_url, [],
                    instance_xml=instance_xml, submission_url=submission_url)
    form.view_url = form_url if eid else ""

    eidn = 0
    cascades: list = []
    for q in p.questions:
        if q.control is None:
            continue
        kind, attrs = q.control
        if kind == "input":
            if attrs.get("type") == "file":
                gkind = "upload"
            else:
                gkind = _TYPE_KIND.get(attrs.get("data-type-xml", "string"), "short")
                if attrs.get("type") == "date":
                    gkind = "date"
        else:
            gkind = _CTRL_KIND.get(kind, kind)  # radio/checkbox/dropdown/paragraph
        if q.itemset and gkind == "dropdown" or (q.itemset and kind in ("radio", "checkbox")):
            pass
        ref = attrs.get("name") or attrs.get("data-name")
        label = _pick(q.labels) or ref.rsplit("/", 1)[-1]
        options, values = [], {}
        if q.itemset:
            byid: dict = {}
            for iid, lang, text, active in q.item_labels:
                byid.setdefault(iid, []).append((lang, text, active))
            items = []
            for iid, cands in byid.items():
                olabel = _pick(cands)
                if olabel:
                    name, attrs = itemsets.get(q.itemset, {}).get(iid, (olabel, {}))
                    options.append(olabel)
                    values[olabel] = name
                    items.append((olabel, name, attrs))
            if items:
                form.option_items[eidn + 1] = items
                cm = re.fullmatch(r"\s*instance\('[^']+'\)/root/item\[\s*(\w+)\s*=\s*current\(\)/\.\./(\w+)\s*\]\s*", q.items_path)
                if cm:
                    cascades.append((eidn + 1, cm.group(1), cm.group(2)))
        for opt in q.options:
            olabel = _pick(opt["labels"]) or opt["value"]
            if not opt["value"] and olabel in ("...", ""):
                continue  # enketo's empty placeholder option
            options.append(olabel)
            values[olabel] = opt["value"]
        eidn += 1
        form.fields.append(Field(label, gkind, eidn, q.required, options))
        if q.repeat:
            form.repeat_ids.add(eidn)
        form.refs[eidn] = ref
        if values:
            form.option_values[eidn] = values
    for eid, child, parent_name in cascades:
        parent = next((i for i, r in form.refs.items() if r.rsplit("/", 1)[-1] == parent_name), None)
        if parent:
            form.cascade[eid] = (child, parent)
    return form


def submit(client, form: KoboForm, answers, allow_real: bool = False) -> bool:
    """POST to {base}/submission/{enketo_id} via kobo.submit (same OpenRosa
    multipart, same loopback-only guard)."""
    return kobo.submit(client, form, answers, allow_real=allow_real)
