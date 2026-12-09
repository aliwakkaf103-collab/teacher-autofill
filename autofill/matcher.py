"""Map form field titles to canonical profile keys, alias-driven (see aliases.py). Deterministic, no model.
Unmatched titles are never guessed: they go to the teacher as chat questions."""
from __future__ import annotations
import re
from .aliases import ALIASES, IGNORE
from .gforms import Field

_NORM = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ؤ": "ؤ"})
_TASHKEEL = re.compile("[\u064b-\u0652\u0640]")


def norm(s: str) -> str:
    s = _TASHKEEL.sub("", (s or "").translate(_NORM)).lower()
    s = re.sub(r"[؟?:*()\[\]«»\"']", " ", s)
    s = re.sub(r"\s*/\s*", "/", s)
    return re.sub(r"\s+", " ", s).strip()


def _compile():
    out = []
    for key, phrases in ALIASES.items():
        for p in phrases:
            exact = p.startswith("=")
            out.append((key, norm(p[1:] if exact else p), exact))
    return out


_COMPILED = _compile()


def key_for(title: str, learned: dict | None = None) -> str | None:
    t = norm(title)
    if learned and t in learned:
        return learned[t]
    if any(norm(i) in t for i in IGNORE):
        return None
    best, best_score = None, 0
    for key, phrase, exact in _COMPILED:
        if not phrase:
            continue
        if exact:
            score = 1000 + len(phrase) if t == phrase else 0
        else:
            score = len(phrase) if phrase in t else 0
        if score > best_score:
            best, best_score = key, score
    return best


def match_option(value: str, options: list[str]) -> str | None:
    v = norm(value)
    for o in options:
        if norm(o) == v:
            return o
    for o in options:
        if v and (v in norm(o) or norm(o) in v):
            return o
    return None


def derived(profile: dict) -> dict:
    """Profile plus first/last name derived from full_name when not given explicitly."""
    p = dict(profile)
    parts = (p.get("full_name") or "").split()
    if parts:
        p.setdefault("first_name", parts[0])
        if len(parts) > 1:
            p.setdefault("last_name", parts[-1])
    return p


def plan(fields: list[Field], profile: dict):
    """-> (answers entry_id->value, needs_human, missing_profile_fields)"""
    learned = profile.get("_aliases") or {}
    prof = derived(profile)
    answers, human, missing = {}, [], []
    for f in fields:
        k = key_for(f.title, learned)
        val = prof.get(k) if k else None
        if k and val:
            if f.options:
                val = match_option(val, f.options)
                if val is None:
                    human.append(f)
                    continue
            answers[f.entry_id] = val
        elif k:
            missing.append(f)
        else:
            human.append(f)
    return answers, human, missing
