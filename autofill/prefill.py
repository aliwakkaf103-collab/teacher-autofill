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
