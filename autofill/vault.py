"""Encrypted per-user profile store. Fernet (AES + HMAC) at rest, key from env.
Telegram ids are hashed on disk. delete() erases the record."""
from __future__ import annotations
import json, os, hashlib
from cryptography.fernet import Fernet, InvalidToken


class Vault:
    def __init__(self, path: str, key: str):
        self.path, self.f = path, Fernet(key.encode())

    @staticmethod
    def new_key() -> str:
        return Fernet.generate_key().decode()

    @staticmethod
    def uid(telegram_id: int) -> str:
        return hashlib.sha256(str(telegram_id).encode()).hexdigest()[:24]

    def _load(self) -> dict:
        if not os.path.exists(self.path):
            return {}
        with open(self.path, "rb") as fh:
            return json.loads(fh.read() or b"{}")

    def _save(self, d: dict):
        tmp = self.path + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(json.dumps(d).encode())
        os.replace(tmp, self.path)

    def get(self, telegram_id: int) -> dict:
        tok = self._load().get(self.uid(telegram_id))
        if not tok:
            return {}
        try:
            return json.loads(self.f.decrypt(tok.encode()))
        except (InvalidToken, ValueError):  # key rotated or record damaged: unreadable == no profile (overwritten on next save)
            return {}

    def put(self, telegram_id: int, profile: dict):
        d = self._load()
        d[self.uid(telegram_id)] = self.f.encrypt(json.dumps(profile, ensure_ascii=False).encode()).decode()
        self._save(d)

    def delete(self, telegram_id: int) -> bool:
        d = self._load()
        gone = d.pop(self.uid(telegram_id), None) is not None
        self._save(d)
        return gone
