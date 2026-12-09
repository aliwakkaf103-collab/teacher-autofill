# teacher-autofill

Telegram bot that fills public Google Forms for Syrian teachers from a one-time encrypted profile.

Decision: server-side Telegram bot (not an on-device extension). Teachers are on phones, where
extensions do not run; Telegram gives onboarding, Stars payments later, and one codebase.
Cost: server briefly sees form content and profile. Mitigations: Fernet encryption at rest, hashed
user ids, pending previews held in memory only, "احذف بياناتي" deletes everything, nothing is
submitted without an explicit "نعم", and nothing is sent while required content questions are unanswered.

Layout: autofill/gforms.py (parse + submit), matcher.py (title -> profile key), vault.py, flow.py (chat state machine), telegram.py (runner).
Run: BOT_TOKEN=... VAULT_KEY=... python -m autofill.telegram   (key from Vault.new_key())
Supports: public Google Forms, KoboToolbox/Enketo (autofill/kobo.py, enketo.py). Phase 2: multi-page, sign-in forms, ministry portal.

Deploy (Railway/any worker host): start command `python -m autofill.telegram` (Procfile). Env: BOT_TOKEN, VAULT_KEY (Fernet key, keep it: losing it makes stored profiles unreadable), VAULT_PATH (point at a persistent volume, e.g. /data/vault.json). Polling only: the bot must have no webhook set.
