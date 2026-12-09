"""Thin Telegram long-poll runner. Env: BOT_TOKEN, VAULT_KEY, VAULT_PATH."""
import os
import httpx
from .flow import Bot
from .vault import Vault


def main():
    api = f"https://api.telegram.org/bot{os.environ['BOT_TOKEN']}"
    http = httpx.Client(timeout=30)
    bot = Bot(Vault(os.environ.get("VAULT_PATH", "vault.json"), os.environ["VAULT_KEY"]), http)
    off = 0
    while True:
        r = http.get(f"{api}/getUpdates", params={"offset": off, "timeout": 25}, timeout=40).json()
        for u in r.get("result", []):
            off = u["update_id"] + 1
            m = u.get("message") or {}
            if m.get("text"):
                http.post(f"{api}/sendMessage", json={"chat_id": m["chat"]["id"],
                                                      "text": bot.handle(m["from"]["id"], m["text"])})


if __name__ == "__main__":
    main()
