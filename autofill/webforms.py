"""Generic web forms (any site that serves a normal HTML <form>): Jotform, Odoo/website forms, school portals, plain HTML.

detect(url, html)      -> platform name
parse_html_form(...)   -> WebForm (a gforms.Form subclass: same fields/answers interface as the other platforms)
submit(client, form, answers) -> bool  (called only from flow.Bot._submit after an explicit confirm)

Protection is respected, never bypassed. A form that carries a CAPTCHA, or needs sign-in, is marked and the bot
will not POST it: the teacher gets the values to enter by hand. Ordinary hidden fields (CSRF tokens the page
itself hands out) are carried along unchanged, as any browser would.
"""
from __future__ import annotations
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

from .gforms import Field, Form

CAPTCHA = re.compile(r"g-recaptcha|grecaptcha|recaptcha/api|h-captcha|hcaptcha|cf-turnstile|turnstile/v0|data-sitekey|arkoselabs|funcaptcha", re.I)
SPA_HOSTS = {  # forms rendered by JavaScript: no server-side HTML to read
    "forms.office.com": "Microsoft Forms", "forms.microsoft.com": "Microsoft Forms",
    "typeform.com": "Typeform", "survey123.arcgis.com": "Survey123", "airtable.com": "Airtable",
    "tally.so": "Tally", "forms.zohopublic.com": "Zoho Forms",
}


@dataclass
class WebForm(Form):
    method: str = "post"
    hidden: dict = field(default_factory=dict)
    option_values: dict = field(default_factory=dict)  # entry_id -> {label: value}
    names: dict = field(default_factory=dict)          # entry_id -> input name
    platform: str = "html"
    protection: str = ""                               # "captcha" | ""


def spa_platform(url: str) -> str:
    host = urlparse(url or "").netloc.lower()
    for h, name in SPA_HOSTS.items():
        if host == h or host.endswith("." + h):
            return name
    return ""


def detect(url: str, html: str = "") -> str:
    host = urlparse(url or "").netloc.lower()
    if "FB_PUBLIC_LOAD_DATA_" in html or "docs.google.com" in host or host == "forms.gle":
        return "google"
    spa = spa_platform(url)
    if spa:
        return spa
    if "jotform." in host or "jotform" in html[:5000].lower():
        return "Jotform"
    if "wufoo." in host:
        return "Wufoo"
    if "<form" in html.lower():
        return "html"
    return "unknown"


VOID = {"input", "br", "hr", "img", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}


def _is_hidden(a: dict) -> bool:
    cls = (a.get("class") or "").lower().split()
    st = (a.get("style") or "").replace(" ", "").lower()
    return ("hidden" in a or "display:none" in st or "visibility:hidden" in st
            or any(c in ("hide", "hidden", "d-none", "honeypot", "sr-only-honeypot") for c in cls))


class _P(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms, self.cur, self.title, self._in_title = [], None, "", False
        self.labels_for, self._label, self._label_txt, self._label_open = {}, None, [], False
        self._sel, self._opt, self._ta = None, None, None
        self.h1 = ""
        self._h1 = False
        self._last_text = ""   # last visible text outside a <label>: the question above a radio/checkbox group
        self.id_text: dict = {}   # element id -> its text (aria-labelledby targets: Jotform spans, sub-labels)
        self._stack: list = []    # open elements: (tag, id, hidden, attrs)
        self._question = ""       # last "form-label"/legend text: the question the next controls belong to
        self._q_buf = None

    def _hidden_now(self):
        return any(h for _, _, h, _ in self._stack)

    def handle_starttag(self, tag, a):
        a = dict(a)
        if tag not in VOID:
            self._stack.append((tag, a.get("id"), _is_hidden(a), a))
            cls = (a.get("class") or "").lower()
            if (tag == "legend" or ("form-label" in cls and "sub-label" not in cls)) and not self._hidden_now():
                self._q_buf = (len(self._stack), [])
        if tag == "title":
            self._in_title = True
        elif tag == "h1" and not self.h1:
            self._h1 = True
        elif tag == "form":
            self.cur = {"attrs": a, "controls": [], "labels_wrap": {}}
            self.forms.append(self.cur)
        elif tag == "label":
            self._label, self._label_txt, self._label_open = a.get("for"), [], True
        elif self.cur is None:
            return
        elif tag in ("input", "textarea", "select"):
            lab_ids = (a.get("aria-labelledby") or "").split()
            anc = next((x[3].get("aria-labelledby") for x in reversed(self._stack) if x[3].get("role") in ("radiogroup", "group") and x[3].get("aria-labelledby")), "")
            c = dict(a, _tag=tag, _label_ref=self._label_txt if self._label_open else [], _prev=self._last_text,
                     _q=self._question, _lab_ids=lab_ids, _anc_ids=(anc or "").split(), _hidden=self._hidden_now())
            if tag == "select":
                c["options"] = []
                self._sel = c
            elif tag == "textarea":
                self._ta = c
            self.cur["controls"].append(c)
        elif tag == "option" and self._sel is not None:
            self._opt = {"value": a.get("value"), "text": []}
            self._sel["options"].append(self._opt)

    def handle_endtag(self, tag):
        if tag not in VOID and self._stack:
            for i in range(len(self._stack) - 1, -1, -1):
                if self._stack[i][0] == tag:
                    if self._q_buf and self._q_buf[0] == i + 1:
                        q = _clean("".join(self._q_buf[1]))
                        if q:
                            self._question = q
                        self._q_buf = None
                    del self._stack[i:]
                    break
        if tag == "title":
            self._in_title = False
        elif tag == "h1":
            self._h1 = False
        elif tag == "label":
            if self._label:
                self.labels_for[self._label] = " ".join("".join(self._label_txt).split())
            self._label, self._label_open = None, False
            self._label_txt = []
        elif tag == "select":
            self._sel = None
        elif tag == "option":
            self._opt = None
        elif tag == "textarea":
            self._ta = None
        elif tag == "form":
            self.cur = None

    def handle_data(self, d):
        if self._in_title:
            self.title += d
        if self._h1:
            self.h1 += d
        for _, i, _, _ in self._stack:
            if i:
                self.id_text[i] = self.id_text.get(i, "") + d
        if self._q_buf:
            self._q_buf[1].append(d)
        if self._opt is not None:
            self._opt["text"].append(d)
        if self._label_open:
            self._label_txt.append(d)
        elif d.strip() and self._opt is None and self._ta is None:
            self._last_text = d.strip()


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip(" *:\u200f\u200e")


def parse_html_form(html: str, url: str = "") -> WebForm:
    plat = detect(url, html)
    p = _P()
    p.feed(html)
    protection = "captcha" if CAPTCHA.search(html) else ""
    forms = [f for f in p.forms if any(c.get("type", "text") not in ("hidden", "submit", "button") or c["_tag"] != "input" for c in f["controls"])]
    if not forms:
        return WebForm(title=_clean(p.title or p.h1), action_url=url, fields=[], platform=plat, protection=protection)
    # the real form is the one with the most visible controls (skips search boxes and newsletter widgets)
    f = max(forms, key=lambda f: sum(1 for c in f["controls"] if c.get("type") not in ("hidden", "submit", "button")))
    attrs = f["attrs"]
    form = WebForm(title=_clean(p.h1 or p.title), action_url=urljoin(url, attrs.get("action") or url),
                   fields=[], method=(attrs.get("method") or "get").lower(), platform=plat, protection=protection)
    groups: dict[str, dict] = {}
    order: list[str] = []
    n = 0
    for c in f["controls"]:
        name, typ, tag = c.get("name"), (c.get("type") or "text").lower(), c["_tag"]
        if tag == "input" and typ == "hidden":
            if name:
                form.hidden[name] = c.get("value", "")
            continue
        if tag == "input" and typ in ("submit", "button", "image", "reset", "file"):
            continue
        if tag == "input" and typ == "password":
            form.login_required = True
            continue
        if not name or c.get("_hidden"):  # honeypots and CSS-hidden fields are never shown or filled
            continue
        by_id = _clean(p.id_text.get(c["_lab_ids"][0], "")) if c["_lab_ids"] else ""
        own = p.labels_for.get(c.get("id", "")) or _clean("".join(c["_label_ref"])) or by_id
        sample = lambda t: bool(re.search(r"@|^[\d\s+()/.-]+$", t or ""))
        q = c.get("_q", "")
        label = own or c.get("aria-label") or c.get("placeholder") or name
        if q and tag != "input" or q and typ not in ("radio", "checkbox"):
            if sample(own) or not own:
                label = q                      # a sample value or nothing: the question is the title
            elif q and own and own.lower() != q.lower() and c["_lab_ids"] and "sublabel" in (c["_lab_ids"][0] or ""):
                label = f"{q} / {own}"         # multi-part question (name: first, last)
        if tag == "input" and typ in ("radio", "checkbox"):
            anc = _clean(p.id_text.get(c["_anc_ids"][0], "")) if c["_anc_ids"] else ""
            label = anc or q or c.get("_prev") or c.get("aria-label") or name  # the question, not the first option
        if name not in groups:
            groups[name] = {"tag": tag, "type": typ, "label": label, "req": "required" in c or c.get("aria-required") == "true", "opts": []}
            order.append(name)
        g = groups[name]
        if tag == "input" and typ in ("radio", "checkbox"):
            g["opts"].append((_clean(own or c.get("value") or label), c.get("value", "on")))
        elif tag == "select":
            g["opts"] = [(_clean("".join(o["text"])), o["value"] if o["value"] is not None else _clean("".join(o["text"]))) for o in c["options"]
                         if o["value"] != "" and (o["value"] or _clean("".join(o["text"])))]  # empty value = placeholder
    for name in order:
        g = groups[name]
        n += 1
        t = g["type"]
        kind = ("dropdown" if g["tag"] == "select" else "radio" if t == "radio" else "checkbox" if t == "checkbox"
                else "paragraph" if g["tag"] == "textarea" else "date" if t == "date" else "text")
        title = _clean(g["label"])
        if kind in ("radio", "checkbox") and g["opts"] and (len(g["opts"]) == 1 or title == name):
            title = title if title != name else g["opts"][0][0]
        opts = [o for o, _ in g["opts"]]
        form.fields.append(Field(title=title, kind=kind, entry_id=n, required=g["req"], options=opts))
        form.names[n] = name
        if g["opts"]:
            form.option_values[n] = dict(g["opts"])
    return form


def build_payload(form: WebForm, answers: dict) -> dict:
    out = dict(form.hidden)
    for eid, v in answers.items():
        name = form.names.get(eid)
        if not name:
            continue
        ov = form.option_values.get(eid)
        if isinstance(v, list):
            out[name] = [ov.get(x, x) if ov else x for x in v]
        else:
            out[name] = ov.get(v, v) if ov else v
    return out


def submit(client, form: WebForm, answers) -> bool | None:
    """Real network POST. Refuses protected forms; the caller must hold an explicit user confirmation."""
    if form.protection or form.login_required or form.method != "post":
        return False
    r = client.post(form.action_url, data=build_payload(form, answers), follow_redirects=True)
    # HTML has no common submission receipt. Do not call a status code success.
    return None if 200 <= r.status_code < 400 else False
