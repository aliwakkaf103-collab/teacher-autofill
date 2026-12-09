"""Build a Google Forms PREFILLED link (usp=pp_url). The teacher opens it signed in and presses Submit."""
from __future__ import annotations
from urllib.parse import quote
from .gforms import Form

MAX_LEN = 6000


def build_link(form_id: str, form: Form, answers: dict) -> str:
    kinds = {f.entry_id: f.kind for f in form.fields}
    parts = ["usp=pp_url"]
    for eid, v in answers.items():
        if kinds.get(eid) in ("grid", "file", "time"):
            continue  # not supported in v1
        for one in (v if isinstance(v, list) else [v]):
            if str(one).strip():
                parts.append(f"entry.{eid}={quote(str(one), safe='')}")
    url = f"https://docs.google.com/forms/d/e/{form_id}/viewform?" + "&".join(parts)
    if len(url) > MAX_LEN:
        raise ValueError("prefilled link too long")
    return url


def build_enketo_link(form, answers: dict) -> str:
    """Enketo/Kobo web-form link with defaults d[/path]=value. Opening it only shows the form with values filled:
    the teacher reviews it in his own browser and presses Submit himself. Nothing is POSTed by the bot."""
    from . import kobo
    base = getattr(form, "view_url", "") or ""
    if not base:
        raise ValueError("no form url")
    base = base.split("?")[0].split("#")[0]
    parts = []
    for eid, v in answers.items():
        fld = next((f for f in form.fields if f.entry_id == eid), None)
        ref = form.refs.get(eid)
        if fld is None or not ref or fld.kind in ("upload", "ack", "repeat"):
            continue
        val = kobo._norm_value(fld, form, v, answers)
        if str(val).strip():
            parts.append(f"d%5B{quote(ref, safe='/')}%5D={quote(str(val), safe='')}")
    url = base + "?" + "&".join(parts)
    if len(url) > 7500:
        raise ValueError("prefilled link too long")
    return url
