"""Chat state machine, transport-agnostic: handle(user_id, text) -> reply text.
register profile -> send form link -> preview -> confirm -> submit -> receipt."""
from __future__ import annotations
import re
from . import enketo, gforms, kobo, matcher, prefill, webforms, profile as prof_mod
from .vault import Vault

URL = re.compile(r"https?://(?:forms\.gle/\S+|docs\.google\.com/forms/\S+)")
KOBO_URL = re.compile(r"https?://\S+")
YES = {"نعم", "ارسل", "أرسل", "yes"}  # explicit only: casual acks like «تمام»/«ok» must never submit
NO_PROFILE = "ما عندك ملف محفوظ بعد، فما في شي لعرضه أو تعديله.\nاكتب «تسجيل» لتدخل بياناتك (أسئلة قصيرة، وتقدر تتخطى)."
NO = {"لا", "الغاء", "إلغاء", "no", "cancel"}


class Bot:
    def __init__(self, vault: Vault, http, fetch=None, cache=None, admins=()):
        self.v, self.http = vault, http
        self.cache, self.admins = cache, set(admins)
        self.outbox: list[tuple[int, str]] = []  # (telegram id, text) the runner drains
        self.fetch = fetch or (lambda u: http.get(u, follow_redirects=True))
        self.pending_file: dict[int, str] = {}  # admin file waiting for its form URL; memory only
        self.state: dict[int, dict] = {}  # memory only; pending previews never persisted

    def handle(self, uid: int, text: str) -> str:
        t = text.strip()
        if uid in self.pending_file and gforms.form_id(t):
            return self.admin_ingest(uid, t, self.pending_file.pop(uid))
        if uid in self.pending_file and t in NO:
            self.pending_file.pop(uid)
            return "أُلغي الملف."
        low = t.lower()
        if low in ("/start", "start"):
            return "أهلاً. أحفظ بياناتك مرة واحدة وأعبّي النماذج عنك.\nتسجيل: إدخال بياناتك (أسئلة قصيرة، وتقدر تتخطى)\nملفي: عرض بياناتك\nتعديل: تغيير حقل\nاحذف بياناتي: حذف كل شي"
        if t == "احذف بياناتي":
            self.state.pop(uid, None)
            return "تم حذف كل بياناتك." if self.v.delete(uid) else "لا توجد بيانات محفوظة."
        if t in ("تسجيل جديد", "ابدأ من جديد"):
            return self._start_reg(uid)
        if t == "تسجيل":
            cur = self.v.get(uid)
            if cur:
                return "عندك بيانات محفوظة:\n" + prof_mod.summary(cur) + "\n\nلتغيير حقل اكتب «تعديل». للبدء من الصفر اكتب «تسجيل جديد»."
            return self._start_reg(uid)
        if t == "محفوظاتي":
            cur = self.v.get(uid) or {}
            sv = cur.get("_saved") or {}
            return ("المحفوظات (%d):\n" % len(sv) + "\n".join(f"• {k}: {v}" for k, v in sv.items()) + "\nلحذفها اكتب «امسح المحفوظات».") if sv else "ما عندك محفوظات."
        if t == "امسح المحفوظات":
            cur = self.v.get(uid)
            if cur and cur.pop("_saved", None) is not None:
                self.v.put(uid, cur)
                return "تم مسح المحفوظات."
            return "ما عندك محفوظات."
        if t == "ملفي":
            cur = self.v.get(uid)
            return (prof_mod.summary(cur) + "\n\nللتغيير اكتب «تعديل».") if cur else NO_PROFILE
        if t == "تعديل":
            cur = self.v.get(uid)
            if not cur:
                return NO_PROFILE
            self.state[uid] = {"mode": "pick", "p": dict(cur), "saved": True}
            return self._pick_list()
        st = self.state.get(uid)
        if st and st["mode"] in ("reg", "edit1", "pick", "review"):
            return self._reg_step(uid, st, t)
        if st and st["mode"] == "ask":
            if t in NO or low in NO:
                self.state.pop(uid)
                return "أُلغي. لم يُرسل شيء."
            return self._answer(uid, st, t)
        if st and st["mode"] == "learn":
            return self._learn_step(uid, st, t)
        if st and st["mode"] == "confirm":
            if t == "احفظ الكل" and st.get("asked"):
                cur = self.v.get(uid)
                sv = cur.setdefault("_saved", {})
                for title, val in st["asked"]:
                    sv[matcher.norm(title)] = val
                self.v.put(uid, cur)
                n = len(st.pop("asked"))
                return (f"حفظت {n} جواب بملفك (مشفّر). المرة الجاية ما رح أسألك عنهم. "
                        + self._confirmation_prompt(st["form"], "اكتب «نعم» للمتابعة أو «لا» للإلغاء."))
            if t == "جدّد" and st.get("saved_ids"):
                byid = {x.entry_id: x for x in st["form"].fields}
                for e in sorted(st.pop("saved_ids")):
                    st["answers"].pop(e, None)
                    st["queue"].append(byid[e])
                    st["human"].append(byid[e])
                st["mode"] = "ask"
                return "تمام، رح أسألك عنها من جديد.\n" + self._ask(st)
            if t == "احفظ" and st.get("fixed"):
                cur = self.v.get(uid)
                for k, v in st.pop("fixed"):
                    cur[k] = v
                self.v.put(uid, cur)
                if not st.get("cand"):
                    return ("حدّثت ملفك بالقيمة الصحيحة. "
                            + self._confirmation_prompt(st["form"], "اكتب «نعم» للمتابعة أو «لا» للإلغاء."))
            if t == "احفظ" and st.get("cand"):
                st["mode"] = "learn"
                st["listed"] = False
                return self._learn_next(st)
            if low in YES or t in YES:
                return self._submit(uid, st)
            if t in NO or low in NO:
                self.state.pop(uid)
                return "أُلغي. لم يُرسل شيء."
            return self._confirmation_prompt(st["form"], "اكتب «نعم» للإرسال أو «لا» للإلغاء.")
        if uid in self.admins and "FB_PUBLIC_LOAD_DATA_" in t:
            return self.admin_ingest(uid, t, t)
        m = URL.search(t) or KOBO_URL.search(t)
        if m:
            return self._preview(uid, m.group(0))
        if not self.v.get(uid):
            return "ما عندك ملف محفوظ بعد. اكتب «تسجيل» لتدخل بياناتك أولاً، وبعدها أرسل رابط النموذج."
        return "أرسل رابط نموذج (Google أو Kobo أو Enketo)، أو اكتب «ملفي» لعرض بياناتك."

    def _preview(self, uid: int, url: str, _form=None) -> str:
        prof = self.v.get(uid)
        if not prof:
            return "سجّل بياناتك أولاً: اكتب «تسجيل»."
        if _form is not None:
            form = _form
        elif enketo.matches(url):
            try:
                form_html, model_xml, final = enketo.fetch_form(self.http, url)
                form = enketo.parse_form(form_html, model_xml, final)
            except Exception:
                return "تعذّر قراءة نموذج Enketo. لن أرسل شيئاً."
        elif kobo.matches(url):
            try:
                xml, final = kobo.fetch_form(self.http, url)
                form = kobo.parse_form(xml, final)
            except Exception:
                return "تعذّر قراءة نموذج Kobo. لن أرسل شيئاً."
        elif not URL.search(url):  # any other site: generic HTML form
            return self._preview_web(uid, url, prof)
        else:
            r = self.fetch(url)
            if getattr(r, "status_code", 200) == 404 or "Page Not Found" in r.text[:600] or "لم يتم نشر هذا المستند" in r.text:
                return "هذا النموذج مو موجود أو انحذف أو ما عاد منشور (الرابط غلط؟). لم يُرسل شيء."
            form = gforms.parse_form(r.text, str(r.url))
        if form.login_required:
            fid = gforms.form_id(str(r.url)) or gforms.form_id(url)
            cached = self.cache.get(fid) if (self.cache and fid) else None
            if cached:
                form = cached
            elif self.cache and fid:
                if self.cache.add_waiter(fid, uid):
                    for a in self.admins:
                        self.outbox.append((a, f"نموذج مقفول جديد يحتاج قراءة (scout): https://docs.google.com/forms/d/e/{fid}/viewform"))
                return ("هذا النموذج مقفول بتسجيل الدخول. طلبت من الإدارة قراءته مرة وحدة، وأول ما يجهز بخبرك وبجهزلك رابط معبّأ. "
                        "لم يُرسل شيء.")
        if form.login_required:
            return ("هذا النموذج مقفل: يطلب تسجيل الدخول بحساب Google، وما بقدر أفتحه أو أعبّيه بدون حسابك. لم يُرسل شيء.\n"
                    "افتحه أنت وانسخ بياناتك من هنا:\n" + "\n".join(f"{k}: {v}" for k, v in prof.items()))
        if not form.fields:
            return "ما قدرت أقرأ أي أسئلة من هذا النموذج (شكله غير مدعوم حالياً). لم يُرسل شيء."
        if form.multi_page and not form.prefill_only:
            return "النموذج متعدد الصفحات، غير مدعوم في هذه النسخة."
        answers, human, missing = matcher.plan(form.fields, prof)
        human = human + missing  # profile fields we don't hold are asked in chat, never sent blank
        saved_ids = set()
        saved = prof.get("_saved") or {}
        if saved:  # answers the teacher chose to keep («احفظ الكل»): reuse them, ask only what is new
            for f in list(human):
                v = saved.get(matcher.norm(f.title))
                if not v or f.kind in ("upload", "checkbox"):
                    continue
                if f.options:
                    v = matcher.match_option(v, f.options)
                    if v is None:
                        continue
                if isinstance(form, kobo.KoboForm) and form.cascade and f.entry_id in form.cascade:
                    continue
                answers[f.entry_id] = v
                saved_ids.add(f.entry_id)
            human = [h for h in human if h.entry_id not in saved_ids]
        if isinstance(form, kobo.KoboForm) and form.cascade:  # dependent dropdowns: only valid choices for the parent answer
            pd = matcher.derived(prof)
            for fld in form.fields:
                if fld.entry_id not in form.cascade:
                    continue
                answers.pop(fld.entry_id, None)
                k = matcher.key_for(fld.title, prof.get("_aliases"))
                valid = [l for l, _ in kobo.cascade_options(form, fld.entry_id, answers)]
                m = matcher.match_option(pd.get(k), valid) if (k and pd.get(k) and valid) else None
                human = [h for h in human if h.entry_id != fld.entry_id]
                if m:
                    answers[fld.entry_id] = m
                else:
                    human.append(fld)
        fix = {}
        pd2 = matcher.derived(prof)
        for fld in form.fields:  # a stored value the form's own list would reject: ask again, never send it
            k = matcher.key_for(fld.title, prof.get("_aliases"))
            if k and pd2.get(k) and fld.options and fld.entry_id not in answers and any(h.entry_id == fld.entry_id for h in human):
                fix[fld.entry_id] = (k, pd2[k])
        if getattr(form, "protection", ""):
            return self._by_hand(form, answers, "محمي بكابتشا (تحقق إنك شخص)")
        req_human = [f for f in human if f.required or f.entry_id in fix]
        self.state[uid] = {"mode": "confirm", "form": form, "answers": answers, "human": human,
                           "queue": list(req_human), "fix": fix, "saved_ids": saved_ids, "asked": []}
        byid = {f.entry_id: f for f in form.fields}
        lines = [f"النموذج: {form.title}", "سأعبّي:"]
        lines += [f"• {byid[e].title}: {a}" for e, a in answers.items() if e not in saved_ids]
        if saved_ids:
            lines.append("من محفوظاتك (مدرسة/جهة) :")
            lines += [f"• {byid[e].title}: {answers[e]}" for e in answers if e in saved_ids]
            lines.append("إذا تغيّر شي منها اكتب «جدّد» وبسألك عنها من جديد.")
        for e, (k, v) in fix.items():
            lines.append(f"⚠️ {byid[e].title}: قيمتك المحفوظة «{v}» مو من خيارات هالنموذج، فما رح أرسلها. رح أسألك عنها.")
        if req_human:
            self.state[uid]["mode"] = "ask"
            lines.append(f"عندي {len(req_human)} أسئلة تحتاج جوابك أنت، سأسألك واحداً واحداً. «لا» للإلغاء.")
            lines.append(self._ask(self.state[uid]))
        else:
            lines.append(self._confirmation_prompt(form,
                         "اكتب «نعم» للإرسال أو «لا» للإلغاء."))
        return "\n".join(lines)

    @staticmethod
    def _by_hand(form, answers, why: str) -> str:
        byid = {x.entry_id: x for x in form.fields}
        vals = [f"• {byid[e].title}: {a}" for e, a in answers.items() if e in byid]
        return (f"هذا النموذج {why}. ما بحاول أتخطى هالحماية ولا بقدر أرسله عنك. لم يُرسل شيء.\n"
                "افتحه أنت وانسخ هالقيم من ملفك:\n" + ("\n".join(vals) if vals else "(ما في قيم جاهزة)"))

    def _preview_web(self, uid: int, url: str, prof: dict) -> str:
        spa = webforms.spa_platform(url)
        pd = matcher.derived(prof)
        if spa:
            return (f"هذا نموذج {spa}: بيُرسم بالجافاسكربت وما بقدر أقرأ أسئلته من الرابط حالياً (مرحلة ثانية). لم يُرسل شيء.\n"
                    "افتحه أنت. اكتب «ملفي» لتنسخ بياناتك.")
        try:
            r = self.fetch(url)
            form = webforms.parse_html_form(r.text, str(r.url))
        except Exception:
            return "تعذّر فتح هالرابط أو قراءته. لم يُرسل شيء."
        if form.login_required:
            return self._by_hand(form, matcher.plan(form.fields, prof)[0], "بيطلب تسجيل دخول بحسابك")
        if not form.fields:
            return f"ما لقيت نموذج عادي بهالصفحة ({form.platform}). لم يُرسل شيء."
        self._web_form = None
        return self._preview(uid, url, _form=form)

    def admin_ingest(self, uid: int, caption: str, html: str) -> str:
        """Admin supplies the signed-in page HTML for a gated form (caption/text must contain its URL)."""
        if uid not in self.admins or not self.cache:
            return "غير مسموح."
        fid = gforms.form_id(caption)
        if not fid:
            return "ما لقيت رابط النموذج في الرسالة. أرسل الملف مع الرابط كتعليق."
        form = gforms.parse_form(html, "")
        if not form.fields:
            return "ما قدرت أقرأ أسئلة من الملف."
        self.cache.put(fid, form)
        waiters = self.cache.pop_waiters(fid)
        for w in waiters:
            self.outbox.append((w, f"جهز النموذج «{form.title}». أرسل الرابط مرة ثانية وبجهزلك رابطاً معبّأ."))
        return f"تمت إضافة «{form.title}» ({len(form.fields)} سؤال). أُبلغ {len(waiters)} معلم."

    def admin_ingest_file(self, uid: int, caption: str, name: str, data: bytes) -> str:
        """Admin file upload: .html, .mhtml/.mht or a PDF print."""
        from . import ingest
        if uid not in self.admins or not self.cache:
            return "غير مسموح."
        kind = ingest.kind_of(name, data)
        if kind == "pdf":
            try:
                labels = ingest.pdf_to_labels(data)
            except Exception:
                return "ما قدرت أقرأ الـPDF. أرسل صفحة محفوظة (.mhtml) أو HTML."
            lines = []
            for s in labels[:80]:
                k = matcher.key_for(s)
                lines.append(f"- {s}" + (f"  ←  {prof_mod.LABELS[k]}" if k in prof_mod.LABELS else ""))
            return ("قرأت عناوين الأسئلة فقط من الـPDF (بدون أرقام الحقول، تأتي لاحقاً من الـscout). لم أخزّن النموذج.\n"
                    + "\n".join(lines))
        html = ingest.mhtml_to_html(data) if kind == "mhtml" else data.decode("utf-8", "replace")
        if not gforms.form_id(caption):
            fid = ingest.form_url_in(html)  # a saved page usually names its own form
            if fid:
                caption = fid
            else:
                self.pending_file[uid] = html  # memory only
                return "استلمت الملف بس ما لقيت رابط النموذج. أرسل لي رابط النموذج (docs.google.com/forms/...) برسالة وبربطه بالملف."
        return self.admin_ingest(uid, caption, html)

    def _learn_next(self, st: dict) -> str:
        if not st["cand"]:
            st["mode"] = "confirm"
            return "تم. " + self._confirmation_prompt(st["form"], "اكتب «نعم» للمتابعة أو «لا» للإلغاء.")
        title, val = st["cand"][0]
        out = f"السؤال: {title}\nجوابك: {val}\nلأي حقل من ملفك؟ اكتب رقمه، أو «تخطي»."
        if not st.get("listed"):
            st["listed"] = True
            out += "\n" + "\n".join(f"{i + 1}) {prof_mod.LABELS[k]}" for i, (_, k, _, _) in enumerate(prof_mod.FIELDS))
        return out

    def _learn_step(self, uid: int, st: dict, t: str) -> str:
        title, val = st["cand"][0]
        if t not in prof_mod.SKIP:
            d = t.translate(prof_mod.AR_DIGITS)
            if not d.isdigit() or not 0 < int(d) <= len(prof_mod.FIELDS):
                return "اكتب رقم الحقل أو «تخطي»."
            _, key, _, kind = prof_mod.FIELDS[int(d) - 1]
            ok, norm_val = prof_mod.validate(kind, val)
            if not ok:
                return "جوابك ما بيناسب هالحقل. اختر حقلاً آخر أو «تخطي»."
            cur = self.v.get(uid)
            cur[key] = norm_val
            cur.setdefault("_aliases", {})[matcher.norm(title)] = key  # per-user learned wording
            self.v.put(uid, cur)
        st["cand"].pop(0)
        return self._learn_next(st)

    def _start_reg(self, uid: int) -> str:
        self.state[uid] = {"mode": "reg", "i": 0, "p": {}, "saved": False}
        return "🔒 بياناتك مشفّرة، لا تُشارك مع أي جهة، وتُحذف متى طلبت («احذف بياناتي»).\nنبدأ. أسئلة قصيرة. «تخطي» لتجاوز سؤال، «تخطي المجموعة» لتجاوز القسم كله.\n\n" + self._q(0)

    @staticmethod
    def _q(i: int) -> str:
        g, k, q, _ = prof_mod.FIELDS[i]
        head = f"[{g}] " if i == 0 or prof_mod.FIELDS[i - 1][0] != g else ""
        return f"{head}{i + 1}/{len(prof_mod.FIELDS)} {q}"

    @staticmethod
    def _pick_list() -> str:
        return "أي حقل تعدّل؟ اكتب رقمه:\n" + "\n".join(
            f"{i + 1}) {prof_mod.LABELS[k]}" for i, (_, k, _, _) in enumerate(prof_mod.FIELDS)) + "\nأو «تم» للحفظ."

    def _review(self, uid: int, st: dict) -> str:
        st["mode"] = "review"
        return "ملفك:\n" + prof_mod.summary(st["p"]) + "\n\nاكتب «تأكيد» للحفظ أو «تعديل» لتغيير حقل."

    def _reg_step(self, uid: int, st: dict, t: str) -> str:
        mode = st["mode"]
        if mode == "review":
            if t == "تأكيد":
                self.v.put(uid, st["p"])
                self.state.pop(uid)
                return "تم الحفظ (مشفّر) ✅. أرسل رابط نموذج لأعبّيه. «ملفي» لعرض بياناتك، «تعديل» لتغييرها."
            if t == "تعديل":
                st["mode"] = "pick"
                return self._pick_list()
            return "اكتب «تأكيد» للحفظ أو «تعديل»."
        if mode == "pick":
            if t == "تم":
                return self._review(uid, st)
            d = t.translate(prof_mod.AR_DIGITS)
            if not d.isdigit() or not 0 < int(d) <= len(prof_mod.FIELDS):
                return "رقم غير صحيح.\n" + self._pick_list()
            st["i"], st["mode"] = int(d) - 1, "edit1"
            return prof_mod.FIELDS[st["i"]][2]
        i = st["i"]
        _, key, _, kind = prof_mod.FIELDS[i]
        if t in prof_mod.SKIP_GROUP and mode == "reg":
            g = prof_mod.FIELDS[i][0]
            while st["i"] < len(prof_mod.FIELDS) and prof_mod.FIELDS[st["i"]][0] == g:
                st["i"] += 1
            return self._review(uid, st) if st["i"] >= len(prof_mod.FIELDS) else self._q(st["i"])
        if t in prof_mod.SKIP:
            if mode == "edit1":
                st["p"].pop(key, None)
        else:
            ok, val = prof_mod.validate(kind, t)
            if not ok:
                return val
            st["p"][key] = val
        if mode == "edit1":
            return self._review(uid, st)
        st["i"] += 1
        if st["i"] < len(prof_mod.FIELDS):
            return self._q(st["i"])
        return self._review(uid, st)

    @staticmethod
    def _opts(st: dict, f) -> list:
        form = st["form"]
        if isinstance(form, kobo.KoboForm) and f.entry_id in form.cascade:
            return [l for l, _ in kobo.cascade_options(form, f.entry_id, st["answers"])]
        return f.options

    def _ask(self, st: dict) -> str:
        f = st["queue"][0]
        opts = self._opts(st, f)
        st.pop("pick", None)
        if not opts:
            return f.title
        if len(opts) > 20:
            return f"{f.title}\n(القائمة طويلة: اكتب اسم الخيار أو جزءاً منه)"
        return f"{f.title}\n" + "\n".join(f"{i}) {o}" for i, o in enumerate(opts, 1)) + "\nاكتب رقم الخيار."

    def _choose(self, st: dict, f, opts: list, t: str):
        """-> (value, None) or (None, retry message)."""
        d = t.translate(prof_mod.AR_DIGITS)
        if st.get("pick"):
            if d.isdigit() and 0 < int(d) <= len(st["pick"]):
                return st["pick"][int(d) - 1], None
            return None, "اكتب رقم الخيار.\n" + "\n".join(f"{i}) {o}" for i, o in enumerate(st["pick"], 1))
        if len(opts) <= 20:
            if f.kind == "checkbox":
                picks = [opts[int(i) - 1] for i in re.findall(r"\d+", d) if 0 < int(i) <= len(opts)]
                return (picks, None) if picks else (None, "رقم غير صحيح.\n" + self._ask(st))
            if not d.isdigit() or not 0 < int(d) <= len(opts):
                return None, "رقم غير صحيح.\n" + self._ask(st)
            return opts[int(d) - 1], None
        n = matcher.norm(t)
        exact = [o for o in opts if matcher.norm(o) == n]
        cands = exact or [o for o in dict.fromkeys(opts) if n and n in matcher.norm(o)]
        if len(cands) == 1:
            return cands[0], None
        if not cands:
            return None, "ما لقيت خيار بهالاسم. جرّب جزءاً آخر من الاسم."
        if len(cands) > 10:
            return None, "في خيارات كتير بتشبه جوابك، اكتب اسماً أدق."
        st["pick"] = cands
        return None, "أي واحد؟\n" + "\n".join(f"{i}) {o}" for i, o in enumerate(cands, 1))

    def _answer(self, uid: int, st: dict, t: str) -> str:
        f = st["queue"][0]
        opts = self._opts(st, f)
        val = t
        if opts:
            val, err = self._choose(st, f, opts, t)
            if err:
                return err
        st.pop("pick", None)
        if f.kind == "date" and not opts:
            p = prof_mod.parse_date(t)
            if not p:
                return "اكتب التاريخ هكذا: 1990/5/20\n" + self._ask(st)
            val = "%04d-%02d-%02d" % p
        if isinstance(val, str) and not matcher.key_for(f.title, (self.v.get(uid) or {}).get("_aliases")):
            st.setdefault("cand", []).append((f.title, val))
        if f.entry_id in st.get("fix", {}):
            st.setdefault("fixed", []).append((st["fix"][f.entry_id][0], val))
        st["answers"][f.entry_id] = val
        if isinstance(val, str) and val:
            st.setdefault("asked", []).append((f.title, val))
        st["human"] = [h for h in st["human"] if h.entry_id != f.entry_id]
        st["queue"].pop(0)
        if st["queue"]:
            return self._ask(st)
        st["mode"] = "confirm"
        byid = {x.entry_id: x for x in st["form"].fields}
        lines = ["الملخص النهائي:"] + [f"• {byid[e].title}: {a}" for e, a in st["answers"].items()]
        tail = [self._confirmation_prompt(st["form"],
                "اكتب «نعم» للإرسال أو «لا» للإلغاء.")]
        if st.get("fixed"):
            tail.insert(0, "صححتلك قيمة محفوظة غلط. اكتب «احفظ» لأحدّث ملفك فيها للمرات القادمة.")
        if st.get("asked"):
            tail.insert(0, "لتحفظ هالأجوبة (بيانات المدرسة/الجهة...) وما أسألك عنها مرة ثانية اكتب «احفظ الكل». بتنحذف مع «احذف بياناتي».")
        if st.get("cand"):
            tail.insert(0, "إذا في جواب من هدول بدك أحفظو بملفك لمرات قادمة اكتب «احفظ».")
        return "\n".join(lines + tail)

    @staticmethod
    def _confirmation_prompt(form, existing_prompt: str) -> str:
        if isinstance(form, kobo.KoboForm) and getattr(form, "view_url", ""):
            return ("اكتب «نعم» لأجهّز لك رابطاً معبّأ، أو «لا» للإلغاء. "
                    "ما رح أرسل النموذج عنك. افتح الرابط وراجع أجوبتك واضغط «إرسال» بنفسك على صفحة النموذج الأصلية.")
        if form.prefill_only:
            return ("اكتب «نعم» لأجهّز لك رابطاً معبّأ، أو «لا» للإلغاء. "
                    "افتح الرابط وأنت مسجّل بحساب Google، راجع أجوبتك واضغط «إرسال» بنفسك.")
        return existing_prompt

    def _submit(self, uid: int, st: dict) -> str:
        if any(f.required for f in st["human"]):
            return "في أسئلة إلزامية تحتاج جوابك، لا يمكن الإرسال بعد."
        self.state.pop(uid)
        form = st["form"]
        if form.prefill_only:  # sign-in form: never POST, hand the teacher a prefilled link
            try:
                link = prefill.build_link(form.form_id, form, st["answers"])
            except ValueError:
                return "الرابط المعبّأ طويل جداً لهذا النموذج، عبّيه يدوياً من ملفك (اكتب «ملفي»)."
            return "افتح الرابط من موبايلك (وأنت مسجّل بحساب Google)، راجع الإجابات، واضغط إرسال بنفسك:\n" + link
        if isinstance(form, kobo.KoboForm) and getattr(form, "view_url", ""):  # Enketo: never POST, teacher presses Submit himself
            try:
                return "افتح الرابط من موبايلك، راجع كل الأجوبة، واضغط إرسال بنفسك (أنا ما بحط شي عنك):\n" + prefill.build_enketo_link(form, st["answers"])
            except ValueError:
                return "الرابط المعبّأ طويل جداً لهذا النموذج. عبّيه يدوياً من ملفك (اكتب «ملفي»)."
        try:
            if isinstance(form, kobo.KoboForm):
                ok = kobo.submit(self.http, form, st["answers"], allow_real=True)  # only after explicit نعم
            elif isinstance(form, webforms.WebForm):
                ok = webforms.submit(self.http, form, st["answers"])  # refuses captcha/login forms itself
            else:
                ok = gforms.submit(self.http, form, st["answers"])
        except Exception:
            ok = False
        if ok:
            return f"✅ الموقع أكّد استلام النموذج: {form.title}"
        return ("⚠️ ما قدرت أتأكد إن الموقع استلم النموذج. "
                "تحقّق من الموقع أو من الجهة صاحبة النموذج قبل ما تعيد الإرسال، حتى ما ينرسل مرتين.")
