"""Thin Telegram long-poll runner. Env: BOT_TOKEN or BOT_TOKEN_FILE, VAULT_KEY, VAULT_PATH."""
import os
import sys
import time
import httpx
from .flow import Bot
from .structcache import StructCache
from .vault import Vault


def main():
    tok = os.environ.get("BOT_TOKEN")
    if not tok and os.environ.get("BOT_TOKEN_FILE"):
        with open(os.environ["BOT_TOKEN_FILE"]) as fh:
            tok = fh.read().strip()
    api = f"https://api.telegram.org/bot{tok}"
    http = httpx.Client(timeout=30)
    vpath = os.environ.get("VAULT_PATH", "vault.json")
    admins = [int(x) for x in os.environ.get("ADMIN_IDS", "").split(",") if x.strip()]
    cache = StructCache(os.environ.get("STRUCT_DIR") or os.path.join(os.path.dirname(os.path.abspath(vpath)), "forms"))
    bot = Bot(Vault(vpath, os.environ["VAULT_KEY"]), http, cache=cache, admins=admins)
    run(bot, http, api, tok, admins, offset_path=os.environ.get("OFFSET_PATH") or os.path.join(os.path.dirname(os.path.abspath(vpath)), "offset"))


def _log(msg):
    print(msg, file=sys.stderr, flush=True)  # never log exception text: httpx errors embed the bot token in the URL


def _load_offset(path):
    try:
        return int(open(path).read().strip())
    except Exception:
        return 0


def _save_offset(path, off):
    try:
        with open(path + ".tmp", "w") as fh:
            fh.write(str(off))
        os.replace(path + ".tmp", path)
    except Exception:
        pass


def run(bot, http, api, tok, admins, offset_path=None, sleep=time.sleep, max_polls=None):
    """Long-poll loop that survives network resets and bad updates. The offset is persisted only after an
    update has been handled, so a crash or reset never drops a message; a poison update is skipped, not retried forever."""
    def say(chat, text):
        while text:  # Telegram caps a message at 4096 chars: split on line breaks
            cut = text if len(text) <= 3800 else text[:3800].rsplit("\n", 1)[0] or text[:3800]
            http.post(f"{api}/sendMessage", json={"chat_id": chat, "text": cut})
            text = text[len(cut):].lstrip("\n")

    def handle(u):
        m = u.get("message") or {}
        doc = m.get("document")
        if doc and m["from"]["id"] in admins and doc.get("file_size", 0) < 15_000_000:
            info = http.get(f"{api}/getFile", params={"file_id": doc["file_id"]}).json()["result"]
            raw = http.get(f"https://api.telegram.org/file/bot{tok}/{info['file_path']}").content
            say(m["chat"]["id"], bot.admin_ingest_file(m["from"]["id"], m.get("caption", ""), doc.get("file_name", ""), raw))
        elif doc:
            say(m["chat"]["id"], "هذا البوت ما بيستقبل ملفات. أرسل رابط النموذج كنص.")
        elif m.get("text"):
            say(m["chat"]["id"], bot.handle(m["from"]["id"], m["text"]))
        while bot.outbox:
            to, text = bot.outbox.pop(0)
            say(to, text)

    off = _load_offset(offset_path) if offset_path else 0
    fails, polls = 0, 0
    while max_polls is None or polls < max_polls:
        polls += 1
        try:
            r = http.get(f"{api}/getUpdates", params={"offset": off, "timeout": 25}, timeout=40).json()
            fails = 0
        except Exception as e:  # connection reset, timeout, bad JSON
            fails += 1
            _log(f"poll error {type(e).__name__}, retry {fails}")
            sleep(min(60, 2 ** min(fails, 6)))
            continue
        for u in r.get("result", []):
            try:
                handle(u)
            except Exception as e:  # a failing update (or a failed reply) must not kill the loop
                _log(f"update {u.get('update_id')} failed: {type(e).__name__}")
                try:  # never leave the teacher in silence
                    say(u["message"]["chat"]["id"], "صار خطأ مؤقت عندي. جرّب مرة ثانية بعد شوي. لم يُرسل شيء.")
                except Exception:
                    pass
            off = u["update_id"] + 1
            if offset_path:
                _save_offset(offset_path, off)


if __name__ == "__main__":
    main()
