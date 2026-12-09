"""Thin Telegram long-poll runner. Env: BOT_TOKEN or BOT_TOKEN_FILE, VAULT_KEY, VAULT_PATH."""
import os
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

    def say(chat, text):
        while text:  # Telegram caps a message at 4096 chars: split on line breaks
            cut = text if len(text) <= 3800 else text[:3800].rsplit("\n", 1)[0] or text[:3800]
            http.post(f"{api}/sendMessage", json={"chat_id": chat, "text": cut})
            text = text[len(cut):].lstrip("\n")
    off = 0
    while True:
        r = http.get(f"{api}/getUpdates", params={"offset": off, "timeout": 25}, timeout=40).json()
        for u in r.get("result", []):
            off = u["update_id"] + 1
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


if __name__ == "__main__":
    main()
