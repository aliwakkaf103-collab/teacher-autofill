"""Read and submit PUBLIC Google Forms (no login). Pure parsing + one POST."""
from __future__ import annotations
import json, re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urlsplit

TYPES = {0: "short", 1: "paragraph", 2: "radio", 3: "dropdown", 4: "checkbox",
         5: "scale", 7: "grid", 9: "date", 10: "time"}
_LOAD = re.compile(r"FB_PUBLIC_LOAD_DATA_\s*=\s*", re.S)


@dataclass
class Field:
    title: str
    kind: str
    entry_id: int | None
    required: bool
    options: list[str] = field(default_factory=list)


@dataclass
class Form:
    title: str
    action_url: str
    fields: list[Field]
    fbzx: str = ""
    multi_page: bool = False
    login_required: bool = False
    prefill_only: bool = False  # sign-in form served from the structure cache: we only build a link
    form_id: str = ""


_ID = re.compile(r"/forms/d/(?:e/)?([A-Za-z0-9_-]{15,})")


def form_id(url: str) -> str:
    m = _ID.search(url or "")
    return m.group(1) if m else ""


def _extract_json(html: str):
    m = _LOAD.search(html)
    if not m:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(html[m.end():])
        return obj
    except ValueError:
        return None


def parse_form(html: str, form_url: str = "") -> Form:
    data = _extract_json(html)
    if data is None:
        return Form("", "", [], login_required=True)
    title = data[3] if len(data) > 3 and isinstance(data[3], str) else ""
    items = data[1][1] or []
    fields, pages = [], 1
    for it in items:
        if it[3] == 8:
            pages += 1
        kind = TYPES.get(it[3])
        if kind is None or len(it) < 5 or not it[4]:
            continue
        a = it[4][0]
        opts = [o[0] for o in (a[1] or []) if o and o[0]]
        fields.append(Field(it[1] or "", kind, a[0], bool(a[2]) if len(a) > 2 else False, opts))
    m = re.search(r'name="fbzx"\s+value="([^"]+)"', html)
    base = form_url.split("/viewform")[0] if form_url else ""
    return Form(title, base + "/formResponse" if base else "", fields,
                m.group(1) if m else "", pages > 1)


def _split_date(v):
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", v) if isinstance(v, str) else None
    return m.groups() if m else None


def build_payload(form: Form, answers: dict) -> dict:
    kinds = {f.entry_id: f.kind for f in form.fields}
    out: dict = {}
    for eid, v in answers.items():
        d = _split_date(v) if kinds.get(eid) == "date" else None
        if d:  # Google date fields post as entry.ID_year / _month / _day
            out[f"entry.{eid}_year"], out[f"entry.{eid}_month"], out[f"entry.{eid}_day"] = (str(int(x)) for x in d)
        else:
            out[f"entry.{eid}"] = v
    if form.fbzx:
        out["fbzx"] = form.fbzx
    return out


class _Receipt(HTMLParser):
    """Recognize a confirmation element, not words in an arbitrary response."""

    markers = {"freebirdFormviewerViewResponseConfirmationMessage",
               "freebirdFormviewerViewResponseConfirmContentContainer",
               "vHW8K"}

    def __init__(self):
        super().__init__()
        self.confirmed = False
        self.form_visible = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.form_visible = True
        if tag == "div" and self.markers.intersection((attrs.get("class") or "").split()):
            self.confirmed = True


def submit(client, form: Form, answers) -> bool:
    """POST once. A 200 at formResponse is not itself a receipt."""
    r = client.post(form.action_url, data=build_payload(form, answers), follow_redirects=True)
    expected = urlsplit(form.action_url)
    received = urlsplit(str(r.url))
    if (r.status_code != 200 or not expected.path.endswith("/formResponse")
            or received[:3] != expected[:3]):
        return False
    receipt = _Receipt()
    receipt.feed(r.text)
    receipt.close()
    return receipt.confirmed and not receipt.form_visible
