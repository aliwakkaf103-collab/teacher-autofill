# Phase 2 spec: sign-in-gated forms (draft, no code)

## Problem
Many ministry forms need a Google sign-in (verified: HTTP 401 "You must sign in" on a real form this week).
The server cannot read or submit them, and must never hold a teacher's Google password.

## Options considered
| Option | Verdict |
|---|---|
| Browser extension | Rejected. Teachers are on phones; Chrome for Android has no extensions. |
| Bookmarklet / Telegram Mini App | Rejected. Google blocks framing of sign-in pages and the Mini App webview has no access to the teacher's Google session. |
| Server logs in as the teacher | Rejected on privacy and ToS: holds government employees' credentials. |
| Screenshot of the form, bot reads it | Fallback only. Gives copyable answers but no entry ids, so no prefill. |
| **Scout once + prefilled link per teacher** | **Chosen.** |

## Chosen design: scout + prefilled link
1. Form structure (questions, entry ids, options) is identical for every teacher. Read it ONCE per form id, not once per teacher.
2. A scout opens the form signed in and extracts FB_PUBLIC_LOAD_DATA_ (same parser as today, gforms.parse_form). Scout = a dedicated service Google account driven by the cloud browser, plus a manual fallback (a trusted teacher or the form's author sends the "Get pre-filled link" URL or page source).
3. Structure cached by form id (no personal data in the cache).
4. Teacher sends the link. Bot matches fields from the teacher's profile (same matcher), asks the content questions in chat (same flow), then replies with a Google PREFILLED LINK: `.../viewform?usp=pp_url&entry.<id>=<value>...`.
5. Teacher taps the link on their phone (already signed in), checks the filled form, presses Submit themselves.

Why this fits: no Google credentials on our side, the teacher keeps the final click (preview-then-confirm is built in), one scout serves all 5000, nothing new to install, one tap of effort.

## Teacher effort
Today manual: 5 to 10 minutes per form. Phase 2: send link, answer content questions only, tap link, tap Submit: about 1 minute for identity-only forms.

## Privacy
- We never see the teacher's Google account or session. We never submit for them.
- The profile is the only personal data held (encrypted, delete-on-request). The prefilled link contains answers in the URL, so it is sent only to that teacher's own chat, never logged, and pending links are not stored.
- Scout account reads structure only, never submits, holds no teacher data.
- Do not log message text; keep the audit trail to counts (forms scouted, links issued).

## Limits (honest)
- Org-restricted forms (only ministry-domain accounts): the scout needs an account in that domain; unknown if we can get one. Otherwise manual fallback.
- Prefill cannot do file uploads; multi-section forms need all sections' entry ids (parser change); dropdown/radio values must match option text exactly.
- To verify live once (needs Ali's own sign-in form, nothing submitted): that a prefilled link opens with values filled on a phone.
- Scout automation of a Google account may breach Google's ToS or trip abuse checks: keep it low volume (one read per new form).
- schools.education-syria.com (JS app with its own login) is a separate problem: needs the teacher's ministry credentials. Recommendation: do NOT store them; revisit with the ministry only.

## 5000-teacher rollout
- Load: one scout read per new form, then only chat messages; one polling worker is enough for thousands of users, move to webhook later. Telegram sends about 30 msgs/sec max, so announce forms in waves, not all at once.
- Needs before launch: persistent storage for the vault (volume or small Postgres), backups of the key, a privacy notice in the bot's first message, a human contact for problems, rate limiting per user, an opt-in consent step.
- Legal/political check with the ministry before a mass launch is Ali's call: this tool handles government employees' data.

## Build order
1. Scout parser for signed-in HTML (reuse parse_form, add sections) + structure cache.
2. Prefill link builder + tests (URL encoding, Arabic, option exact match, length cap).
3. Bot flow branch: login_required -> cache hit -> same questions -> prefilled link.
4. One live check on Ali's own sign-in form.
