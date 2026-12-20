# subroutiner

Keeps people's reminders and texts each one when its time comes. A reminder is the one kind of
subroutine there is for now: fixed words, sent at fixed times. One reminder can hold several
texts ("stretch" on weekdays at 7, "call home" on Sundays at 6).

You make and change reminders by talking: text the bot, or type to `say.py`. There is no file
to edit by hand, so every reminder is made the same way and kept in the same place.

## How a text becomes a reminder

```
you text the bot
   │
textbot ── hands the text to the engine, with its notes on your latest messages
   │
engine (incoming.py)
   1. STOP / START ............ handled at once, no model
   2. the bot's last message is waiting for your answer ("reply yes to set it")
        └─ straight to that reminder's session
   3. otherwise one model call sorts the text into a fixed answer:
        none ..... ordinary chat: the engine passes, textbot's chatbot answers
        list ..... the engine lists your reminders itself
        new ...... a new session in your symphony
        change N . reminder N's own session
   │
orchestra runs the "reminders" agent in that session (agents/reminders.md)
   the agent can do four things, each checked by the engine:
     set_reminder ......... write a draft            -> you are shown it, and asked to reply yes
     confirm_reminder ..... you said yes             -> it is set
     cancel_reminder ...... you want it gone
     not_about_reminders .. this text isn't about it -> back to step 3
```

- **One symphony per person, one session per reminder.** textbot keeps the person's ordinary
  chat in the same symphony, as one more session. The session is the conversation that
  made the reminder. Changing it later continues the same session. The book records which
  session each reminder has, and the session is told which reminder it is.
- **What you're told is written by code, from the book**, never by the model: "Not set yet. #3:
  ...", "Set. #3: ...", "Cancelled #3." So what you read is what will be sent.
- **Nothing is set without your yes.** A draft sends nothing. While a change is waiting for
  your yes, the old times keep running.
- **Every answer carries a note**: a category from a fixed list (`proposed`, `asked`, `said`,
  `confirmed`, `cancelled`, `listed`, `stopped`, `started`, `chat`, and `delivered` for a
  reminder going out), plus the reminder and session. textbot keeps the notes beside its copy
  of the conversation, without the words, and sends the latest back with your next text. That
  is how "yes" finds its draft.
- **Each time a reminder is sent**, a line is added to its session ("Sent Tue Dec 16 at 7:00
  AM: "stretch""), with no model call.

## Files

| File | What it is |
|---|---|
| `engine.py` | Starts everything. Does the agent's four tools, and every minute sends what is due. |
| `reminder.py` | What a reminder is: checking entries, when each is due, saying one in words. |
| `book.py` | The saved state, `book.json`. |
| `incoming.py` | Where an incoming text goes (the three steps above), and the replies. |
| `orchestra.py` | Asks orchestra's gateway: the sorting call, sessions, notes. |
| `textbot.py` | Sends a text through textbot's notify service. |
| `agents/reminders.md`, `tools.py` | The agent and its tools. orchestra loads and runs these; each tool only passes the call to the engine. |
| `say.py` | The same door textbot uses, from the terminal. |
| `link_textbot.py` | Run once per person: gives the engine and textbot their shared token and lists the person for it. |
| `web.py`, `web/`, `accounts.py`, `account.py` | The page, and who can sign in to it. |
| `catseye.py`, `env.py` | Reporting to catseye; reading and writing private files. |

## Run it

It runs under launchd as `com.hanmo.subroutiner` (`launchd/install.sh`), on the Mac's own
Python 3.9 with nothing installed:

```bash
/usr/bin/python3 engine.py ~/.subroutiner
```

It needs orchestra's gateway running (port 8001), with the symphony routes.

Try it without texting anyone. Replies are printed; reminders you set are real:

```bash
/usr/bin/python3 say.py me
```

Tests: `hotel test` (lint, and the unit tests with a fake clock, a scripted agent and a pretend textbot).

## Ports and health

Two ports, both on 127.0.0.1 only:

- `PORT` (8796): everything below. It refuses a request addressed to any name but `127.0.0.1` or `localhost`.
- `PAGE_PORT` (8797): the public server, for Tailscale Funnel. Only `/health`, the page and its `/api/`: the doors (`/message`, `/tool`) aren't on it, so nothing outside can reach them. Its answers may be read by the page on `PAGE_ORIGIN` (default `https://adgnvtefc.github.io`).

Each port serves 64 (local) or 32 (public) connections at once and closes any more straight away; a connection silent for 30 s (local) or 10 s (public) is dropped. Sign-in allows 10 tries a minute per caller (on the public port, the address Funnel adds last to `X-Forwarded-For`) and 60 a minute for everyone together.

| | |
|---|---|
| `GET /health` | `ok`, or `issues: ...` (a send that may not have gone out, orchestra not answering, the clock behind, no link to textbot). monitor-hub lists it. |
| `GET /` | The page. A column on the left (a bar across the top on a phone): **My Subroutines** (sign in with your phone number and password to see your own reminders), under it **Create a Subroutine** (fill in a template's sentence and press Create: it's set at once), and, at its end, **Subroutine Templates** (each template as a technical document: its fill-in-the-blank sentence with a Create Now button, where you set one up, inputs, parameters and outputs). |
| `GET /api/templates`, `GET /api/me` | What the page shows. The templates are written in `reminder.py` (`TEMPLATE`). `/api/me` needs a sign-in. |
| `POST /api/create` | `{"entries": [...]}`: a reminder made on the page, checked like the agent's and set at once. Needs a sign-in. It has no session in orchestra until its owner first texts about it ("change #N"); that conversation becomes its session, and the agent is told which reminder it is. |
| `POST /message` | A text someone sent: `{"from", "text", "recent"}` -> `{"reply", "note"}`. Needs textbot's token, or this run's own. |
| `POST /tool` | The agent using a tool. Needs this run's own token. |

## Data

In `~/.subroutiner/`, this account only:

- `book.json`: the reminders (see `book.py`).
- `env`: `TEXTBOT_TOKEN=...`, shared with textbot (its `NOTIFY_TOKEN_SUBROUTINER`). Without it nothing can be sent, and `/health` says so.
- `running.json`: where the running engine listens and a token made fresh at each start. `tools.py` and `say.py` read it.
- `accounts.json`: who can sign in to the page. Make one with `python3 account.py NAME`.

The conversations themselves are orchestra's: `~/.orchestra/subroutiner/symphonies/<person>/sessions/`.

## Sending rules

- A text is sent in the minute it is due. If textbot is down, or texted that person within the
  last 5 minutes, it is tried again each minute for up to an hour, then dropped as missed.
- A text that may have gone out is never sent again. The engine writes "sending" before each
  send, so even a crash mid-send can't cause a second one.
- STOP holds everything for that person until START.
- A reminder texts only its owner: the person whose message made it.

## Tailnet or public

Public, for the page only. It's published at https://adgnvtefc.github.io/subroutiner/ (`.github/workflows/pages.yml` publishes `web/` on every push to main) and calls `PAGE_PORT` through Tailscale Funnel at `https://hanmos-mac-studio.tail6c4683.ts.net/subroutiner`, because people without an account should be able to see what it can do. `PORT`, with the doors, is never passed to Funnel. monitor-hub lists both ports.

## catseye events

Sent as site `subroutiner`: `subroutine_made {entries}`, `subroutine_cancelled {}`,
`subroutine_ran {ok}`, `sign_in {ok}`. Never who, never words.

## Exceptions and flags

- **catseye drops these events** until `subroutiner` is added to its site list, which needs Hanmo's approval.
- **Sorting isn't recorded.** The one model call that sorts each text goes through orchestra's
  keep-nothing path, since most texts it sees are ordinary chat. Reminder conversations are kept, as sessions.
- **A daily reminder's session grows** by one line per text sent. orchestra has no trimming of long sessions yet.
- **The agent is the local model** and can misread a request. The guard is that you are shown
  the draft, written by code, before anything is set.
- **Each model call is capped** (`max_tokens: 1500` in the agent file). A reply cut off there is
  never sent to anyone; the text is answered by the chatbot instead.
- **`tools.py` runs inside orchestra's process**, not the engine's, and reads `running.json` to reach the engine.
- **Passwords use PBKDF2**, not scrypt: the Mac's Python has no scrypt. Sign-ins are kept in memory, so a restart signs everyone out.
- **The page's keyboard glide** (phone_app_dev_considerations) isn't built. The text fields are on the sign-in form and the message box in a template's sentence.
- **monitor-hub's unmerged tile for the old engine** read `/api/status`, which is gone.
