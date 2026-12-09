"""Chat state machine, transport-agnostic: handle(user_id, text) -> reply text.
register profile -> send form link -> preview -> confirm -> submit -> receipt."""
from __future__ import annotations
import re
from . import enketo, gforms, kobo, matcher, profile as prof_mod
from .vault import Vault

URL = re.compile(r"https?://(?:forms\.gle/\S+|docs\.google\.com/forms/\S+)")
KOBO_URL = re.compile(r"https?://\S+")
YES = {"نعم", "اي", "أي", "تمام", "ارسل", "أرسل", "yes", "ok", "y"}
NO = {"لا", "الغاء", "إلغاء", "no", "cancel"}


class Bot:
    def __init__(self, vault: Vault, http, fetch=None):
        self.v, self.http = vault, http
        self.fetch = fetch or (lambda u: http.get(u, follow_redirects=True))
        self.state: dict[int, dict] = {}  # memory only; pending previews never persisted

    def handle(self, uid: int, text: str) -> str:
        t = text.strip()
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
        if t == "ملفي":
            cur = self.v.get(uid)
            return (prof_mod.summary(cur) + "\n\nللتغيير اكتب «تعديل».") if cur else "ما عندك ملف. اكتب «تسجيل»."
        if t == "تعديل":
            cur = self.v.get(uid)
            if not cur:
                return "ما عندك ملف. اكتب «تسجيل»."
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
        if st and st["mode"] == "confirm":
            if low in YES or t in YES:
                return self._submit(uid, st)
            if t in NO or low in NO:
                self.state.pop(uid)
                return "أُلغي. لم يُرسل شيء."
            return "اكتب «نعم» للإرسال أو «لا» للإلغاء."
        m = URL.search(t) or KOBO_URL.search(t)
        if m:
            return self._preview(uid, m.group(0))
        return "أرسل رابط نموذج Google، أو اكتب «تسجيل» لإدخال بياناتك."

    def _preview(self, uid: int, url: str) -> str:
        prof = self.v.get(uid)
        if not prof:
            return "سجّل بياناتك أولاً: اكتب «تسجيل»."
        if enketo.matches(url):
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
        else:
            r = self.fetch(url)
            form = gforms.parse_form(r.text, str(r.url))
        if form.login_required:
            return ("هذا النموذج مقفل: يطلب تسجيل الدخول بحساب Google، وما بقدر أفتحه أو أعبّيه بدون حسابك. لم يُرسل شيء.\n"
                    "افتحه أنت وانسخ بياناتك من هنا:\n" + "\n".join(f"{k}: {v}" for k, v in prof.items()))
        if not form.fields:
            return "ما قدرت أقرأ أي أسئلة من هذا النموذج (شكله غير مدعوم حالياً). لم يُرسل شيء."
        if form.multi_page:
            return "النموذج متعدد الصفحات، غير مدعوم في هذه النسخة."
        answers, human, missing = matcher.plan(form.fields, prof)
        human = human + missing  # profile fields we don't hold are asked in chat, never sent blank
        req_human = [f for f in human if f.required]
        self.state[uid] = {"mode": "confirm", "form": form, "answers": answers, "human": human,
                           "queue": list(req_human)}
        byid = {f.entry_id: f for f in form.fields}
        lines = [f"النموذج: {form.title}", "سأعبّي:"]
        lines += [f"• {byid[e].title}: {a}" for e, a in answers.items()]
        if req_human:
            self.state[uid]["mode"] = "ask"
            lines.append(f"عندي {len(req_human)} أسئلة إلزامية تحتاج جوابك أنت، سأسألك واحداً واحداً. «لا» للإلغاء.")
            lines.append(self._ask(self.state[uid]))
        else:
            lines.append("اكتب «نعم» للإرسال أو «لا» للإلغاء.")
        return "\n".join(lines)

    def _start_reg(self, uid: int) -> str:
        self.state[uid] = {"mode": "reg", "i": 0, "p": {}, "saved": False}
        return "🔒 بياناتك مشفّرة، لا تُشارك مع أي جهة، وتُحذف متى طلبت («احذف بياناتي»).\nنبدأ. أسئلة قصيرة، وأي سؤال بتقدر تكتب «تخطي».\n\n" + self._q(0)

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
    def _ask(st: dict) -> str:
        f = st["queue"][0]
        if f.options:
            return f"{f.title}\n" + "\n".join(f"{i}) {o}" for i, o in enumerate(f.options, 1)) + "\nاكتب رقم الخيار."
        return f.title

    def _answer(self, uid: int, st: dict, t: str) -> str:
        f = st["queue"][0]
        val = t
        if f.options:
            if f.kind == "checkbox":
                idx = [x for x in re.findall(r"\d+", t.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")))]
                picks = [f.options[int(i) - 1] for i in idx if 0 < int(i) <= len(f.options)]
                if not picks:
                    return "رقم غير صحيح.\n" + self._ask(st)
                val = picks
            else:
                d = t.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
                if not d.isdigit() or not 0 < int(d) <= len(f.options):
                    return "رقم غير صحيح.\n" + self._ask(st)
                val = f.options[int(d) - 1]
        if f.kind == "date" and not f.options:
            p = prof_mod.parse_date(t)
            if not p:
                return "اكتب التاريخ هكذا: 1990/5/20\n" + self._ask(st)
            val = "%04d-%02d-%02d" % p
        st["answers"][f.entry_id] = val
        st["human"] = [h for h in st["human"] if h.entry_id != f.entry_id]
        st["queue"].pop(0)
        if st["queue"]:
            return self._ask(st)
        st["mode"] = "confirm"
        byid = {x.entry_id: x for x in st["form"].fields}
        lines = ["الملخص النهائي:"] + [f"• {byid[e].title}: {a}" for e, a in st["answers"].items()]
        return "\n".join(lines + ["اكتب «نعم» للإرسال أو «لا» للإلغاء."])

    def _submit(self, uid: int, st: dict) -> str:
        if any(f.required for f in st["human"]):
            return "في أسئلة إلزامية تحتاج جوابك، لا يمكن الإرسال بعد."
        self.state.pop(uid)
        form = st["form"]
        try:
            if isinstance(form, kobo.KoboForm):
                ok = kobo.submit(self.http, form, st["answers"], allow_real=True)  # only after explicit نعم
            else:
                ok = gforms.submit(self.http, form, st["answers"])
        except Exception:
            ok = False
        return f"✅ أُرسل النموذج: {st['form'].title}" if ok else "⚠️ لم أستطع تأكيد الإرسال. تحقق من النموذج يدوياً."
