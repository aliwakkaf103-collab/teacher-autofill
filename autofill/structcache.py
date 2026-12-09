"""Structure cache for sign-in-gated forms. Holds ONLY form structure (questions, entry ids, options),
never teacher data. Waiters hold Telegram ids until the form is scouted, then are cleared."""
from __future__ import annotations
import json, os
from dataclasses import asdict
from .gforms import Field, Form


class StructCache:
    def __init__(self, directory: str):
        self.dir = directory
        os.makedirs(directory, exist_ok=True)

    def _p(self, name: str) -> str:
        return os.path.join(self.dir, name)

    def get(self, fid: str) -> Form | None:
        try:
            with open(self._p(f"form_{fid}.json"), encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            return None
        return Form(d["title"], "", [Field(**f) for f in d["fields"]], "", d.get("multi_page", False),
                    False, True, fid)

    def put(self, fid: str, form: Form):
        d = {"title": form.title, "multi_page": form.multi_page, "fields": [asdict(f) for f in form.fields]}
        with open(self._p(f"form_{fid}.json"), "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False)

    def _pending(self) -> dict:
        try:
            with open(self._p("pending.json"), encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def add_waiter(self, fid: str, uid: int) -> bool:
        """-> True if this form id was not pending before (admin should be notified)."""
        p = self._pending()
        new = fid not in p
        p.setdefault(fid, [])
        if uid not in p[fid]:
            p[fid].append(uid)
        with open(self._p("pending.json"), "w", encoding="utf-8") as fh:
            json.dump(p, fh)
        return new

    def pop_waiters(self, fid: str) -> list:
        p = self._pending()
        w = p.pop(fid, [])
        with open(self._p("pending.json"), "w", encoding="utf-8") as fh:
            json.dump(p, fh)
        return w

    def pending_ids(self) -> list:
        return list(self._pending())
