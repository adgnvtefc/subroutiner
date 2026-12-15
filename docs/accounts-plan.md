# Accounts: the plan

What was asked for (2026-12-15): each person has their own page, signed in to with their phone
number and a password; the Mac's owner picks their own password. This follows the shape every
app's accounts share. No password ever goes in this file or anywhere in the repo.

| # | Decision |
|---|---|
| 1 | Invite-only. An account is made on the Mac with `python3 account.py NAME`. There is no sign-up page. |
| 2 | The sign-in name is the person's phone number. It's read from textbot's `contacts.json` (under `"chat"`), so only someone the chatbot answers can have an account. Typed in any form; the last ten digits are compared. |
| 3 | The password is typed on the Mac at a hidden prompt, twice. At least 8 characters. Never in a file, a command line or the shell's history. |
| 4 | Only a slow hash is stored: PBKDF2-HMAC-SHA256, 600,000 rounds, a 16-byte random salt per account, compared in constant time. (Not scrypt: the Mac's own Python has none. See the README's flags.) |
| 5 | Signing in gives a token of 32 random bytes. The engine keeps only its SHA-256, in memory. It travels as a `Bearer` header, not a cookie. |
| 6 | A sign-in lasts 30 days. Restarting the engine ends every sign-in. |
| 7 | At most 10 sign-in tries a minute, everyone together. A wrong number and a wrong password get the same answer, in the same time. |
| 8 | A person sees their own subroutines, waiting texts and recent sends, and nobody else's. |
| 9 | An account made with `--operator` also sees the pipelines that belong to no one. |
| 10 | The page sets a Content-Security-Policy (`default-src 'self'`) and loads nothing from elsewhere. Everything is put on the page as text, never as HTML. |
| 11 | Accounts live in `~/.subroutiner/accounts.json`, readable only by this Mac account. No real name or number is in the repo. |

Not decided:

- Serving the page beyond the Mac (tailnet or public). Until then the password travels only to 127.0.0.1.
- Whether `/api/status` (everyone's labels, no token, read by monitor-hub) should need one.
- Changing a password from the page. Today it's `account.py` again.
