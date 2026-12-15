# subroutiner

Runs subroutines: pipelines of **trigger → process → output**, fed by inputs. There are two ways
to make one, and one system that runs them. Write it by hand in the pipeline file, or text the bot:

> remind me at 10 pm tomorrow to buy groceries
> text me every morning at 8 am the weather forecast for new york city
> what do i have scheduled · cancel #2 · STOP

However it was made, it runs by the same rules, and where it is (its next time, its runs) is saved
in the same file after every run. Each person can see their own on the engine's page.

| File | Its job |
|---|---|
| `engine.py` | Loads the pipelines and runs each one whose trigger matches an event. Start here. |
| `inputs.py` | Where events come from: `clock` (every minute), `cli` (typed lines), `textbot` (texts people send the bot). |
| `triggers.py` | When a pipeline runs: `message`, `once` (a date and time), `daily` (a time, on some or all days). |
| `manage.py` | The `manage` process: reads one text with the model and makes, lists or cancels the sender's subroutines. |
| `ask.py`, `tools.py` | The `ask` process: the model writes the text each run, and may use a tool (`weather`). |
| `outputs.py` | Where text goes: `print`, `reply` (back to the sender), `textbot` (a text, through the outbox). |
| `book.py` | What's kept between runs, in `book.json`: texted subroutines, where every pipeline is, the outbox, who said STOP. |
| `orchestra.py` | The one place a model is called, through orchestra's gateway. |
| `web.py`, `health.py`, `env.py` | The local web server, `/health`, and reading and writing private files. |
| `web/` | The page: `index.html`, `app.js` (turns the engine's data into plain sentences), `style.css`. |
| `accounts.py`, `account.py` | Who can sign in to the page, and the script that makes an account. |
| `catseye.py` | Tells catseye that something happened (never who or what). |
| `link_textbot.py` | One-time set-up of the link with textbot. |

## Run

```bash
python3 engine.py pipelines.example.json
```

Then type `remind me in 2 minutes to stretch`. Python 3.9 standard library only.

```bash
hotel test
```

runs the lint and the unit tests (`python3 -m unittest`); `hotel test --full` adds the end-to-end
test, which starts the real program with a stand-in model and textbot (about a minute).

As a service (starts at login, restarts if it stops): `./launchd/install.sh`

## The page

`http://127.0.0.1:8796/` on the Mac. It has two tabs:

- **Yours**: after signing in, your own subroutines. Each one says when it runs, what it sends and
  where, where it is right now (waiting, writing, sending), when it runs next, and how its last run
  went. Below them: texts written and waiting to go, and the texts sent to you lately (when and
  which, never the words).
- **What you can set up**: the kinds of subroutine you can ask for by text, with an example text
  for each, how to list, cancel, STOP and START, and the parts every pipeline is made of. No
  sign-in needed.

You sign in with your phone number and a password. Make an account on the Mac:

```bash
python3 account.py NAME
```

`NAME` is what textbot calls the person under `"chat"` in its `contacts.json`; their number is
read from there and never printed. It asks for the password at a prompt that doesn't show it.
Running it again replaces the password. The engine needs no restart. Add `--operator` for the
person who runs the Mac: they also see the pipelines that belong to no one (the plumbing in the
pipeline file, like `by-text`). The design is in `docs/accounts-plan.md`.

A pipeline written by hand shows on a person's page if it says `"owner": "NAME"` (and, if you
like, a `"label"`).

## How a text becomes a subroutine

1. textbot's chatbot offers each text from someone it answers to the engine first:
   `POST /message {"from": name, "text": …}`. The engine answers `{"reply": text}` if a pipeline
   took it (textbot sends that reply) or `{"reply": null}` (textbot's chat model answers as before).
2. The `by-text` pipeline takes it if the sender is in its `from` list: its `manage` process makes
   one model call with three tools, `schedule`, `cancel` and `show`. No tool call means it wasn't
   about subroutines.
3. Code, not the model, checks the date and time, writes the reply ("Set #1: …"), and adds the
   subroutine to `book.json`: a `once` or `daily` trigger, a `template` (fixed words) or `ask`
   (the model writes it each time) process, and a `textbot` output to the person who asked.
4. When its minute comes, its text goes into the outbox and from there to textbot's notify
   service, the only way a text leaves.

`STOP` and `START` (any capitals, with or without a full stop) are handled by the engine with no
model: STOP holds every subroutine and queued text for that person until they text START.

## Port, health and API

`PORT` (default 8796), on 127.0.0.1 only.

- `GET /health`: `ok`, or `issues: …` (the clock fell behind, a run has been going over 10 minutes,
  N pipelines failed on their last run, texts stuck in the outbox, textbot refuses the engine's
  token, the last text wasn't sent or may not have gone out).
  Counts only. Registered on monitor-hub.
- `GET /api/status`: every subroutine and where it is (`waiting`, `processing`, `sending`, `done`,
  `stopped`), the outbox, and the last 30 sends (who and when, never the words). monitor-hub's
  subroutiner page draws this.
- `GET /api/kinds`: the kinds of subroutine there are, in plain words. The page's second tab draws this.
- `GET /api/me`: the signed-in person's own subroutines, waiting texts and recent sends. Needs
  their sign-in token.
- `POST /api/sign-in` `{"number", "password"}` → `{"token"}`; `POST /api/sign-out`.
- `POST /message`: for textbot only; needs the shared token.

## catseye events

The engine posts these to catseye's collector (site `subroutiner`). They say that something
happened and what kind, never who, never a label, never a text's words. Set `CATSEYE_URL` to
nothing to turn them off; the tests and the end-to-end test never send any.

| Event | When | Fields |
|---|---|---|
| `subroutine_made` | someone made one by text | `when` (`once`/`daily`), `writes` (`fixed`/`model`) |
| `subroutine_ran` | a scheduled run finished | `ok`, `when`, `writes`, `late` |
| `subroutine_cancelled` | someone cancelled one by text | `when` |
| `sign_in` | someone tried to sign in to the page | `ok` |

## Data

`~/.subroutiner/` (owner-only):

- `pipelines.json`: the hand-written pipelines and which inputs are on.
- `book.json`: texted subroutines, where every pipeline is (its next time, its runs), the outbox,
  who said STOP. It holds what people asked to be reminded of.
- `accounts.json`: each account's name, phone number and password hash. Never the password.
- `env`: `TEXTBOT_TOKEN`, the token shared with textbot.
- `engine.log`: `print` output and errors.

## Linking to textbot

```bash
python3 link_textbot.py NAME
```

`NAME` is what textbot calls the person under `"chat"` in its `contacts.json`. It makes one token
and puts it in textbot's `.env` (`NOTIFY_TOKEN_SUBROUTINER`) and `~/.subroutiner/env`, lists the
person under `"subroutiner"` in textbot's contacts, and adds the `textbot` input and the `by-text`
pipeline to `~/.subroutiner/pipelines.json`. It prints no number and no token. Then restart
textbot (notify and the chatbot) and the engine. Only people in `by-text`'s `from` list can make
subroutines, and each can only see, cancel and be texted by their own.

## Rules it keeps

- **A text is never sent twice.** That rule wins over "always delivered":
  - A subroutine's next time is moved on only in the same save that queues its text, and nothing
    is locked or changed while the model writes. Stop the engine at any point and the run is
    neither lost nor repeated.
  - A text is marked "sending" before the send. If the engine stops mid-send, it's noted as
    "unknown" and not sent again.
  - What textbot's notify answers decides the rest. *Certainly not sent* (this person was texted
    under 5 minutes ago, notify isn't running, or it refuses the engine's token): the text waits
    and is tried again each minute. *Might have been sent* (Messages failed or timed out, or no
    answer came back in time): it's noted as "unknown" and dropped, and `/health` says the last
    text may not have gone out. *Never can be* (unknown contact): dropped, and noted.
- **One system.** A pipeline written by hand and one made by text are run by the same code and
  remembered in the same file. Stop the engine and start it again, and both pick up where they
  were. The only differences are where the definition lives (`pipelines.json` or `book.json`) and
  so how it's removed (edit the file, or text "cancel #2"). Editing a hand-written pipeline's
  trigger starts it afresh.
- **Missed times.** A one-time subroutine always runs, marked "(Late: …)" if over 5 minutes late.
  A repeating one runs if under an hour late; older ones are skipped, so a week off doesn't send a
  week of forecasts.
- **A failed run** (the model is down) is tried again on the next two minutes. After that a
  repeating one waits for its next time; a one-time one texts the person that it couldn't be
  written, by name, and ends.
- **Cancelling** also drops that subroutine's text if it was still waiting to go, and one
  cancelled while the model is writing sends nothing.
- **Who.** Only people in `by-text`'s `from` list can make subroutines. A subroutine's owner and
  who it texts come from who sent the text, never from the model; the model only picks a tool and
  its arguments, and every argument is checked in code.
- **textbot's limits apply.** One text per person per 5 minutes, 300 characters. The outbox waits
  out the 5 minutes; longer text is cut with "…".
- **A cut-off model reply is never used**, so the model's unfinished thinking can't be texted.
- **The web server** answers on 127.0.0.1 only, and only requests addressed to `127.0.0.1` or
  `localhost` (so a web page can't reach it through a browser). `/message` needs the token.
- At most 20 subroutines per person.

## Exceptions and flags

- **Every text from someone in `from` costs one extra model call** (about 2 s) before the chat
  model answers, and orchestra records it under the app `subroutiner`. Set `ORCHESTRA_URL` to
  `http://127.0.0.1:8001/subroutiner/ephemeral/v1` to keep nothing.
- **Open-Meteo** (`tools.py`): the `weather` tool sends the place name to api.open-meteo.com, with
  no key. It's a dependency not yet agreed.
- **The catseye events above were chosen by the agent that built them** and haven't been
  approved one by one. Page views aren't counted: that needs catseye's script, loaded from another
  address, and the page loads nothing from anywhere but the engine.
- **The page is only reachable on the Mac** (127.0.0.1). Opening it from a phone needs
  `tailscale serve` and a change to which addresses the server answers to: not done, not decided.
- **Passwords are hashed with PBKDF2-HMAC-SHA256 (600,000 rounds), not scrypt.** The Mac's own
  Python (3.9, which launchd runs the engine with) has no scrypt. Both are standard-library.
- **Sign-ins are kept in memory.** Restarting the engine signs everyone out; they sign in again.
- **The password travels to 127.0.0.1 without HTTPS**, which is fine on the Mac itself and must
  change before the page is served anywhere else.
- **The on-screen keyboard isn't handled** the way the phone rules ask (the screen gliding up with
  it). The page fits a phone screen and only its list scrolls, but it can't be opened on one yet.
- **A hand-written pipeline isn't in the list a person gets by text** ("what do i have
  scheduled"), and can't be cancelled by text. It is on their page.
- **One text only.** The engine can't ask a follow-up question ("what time?"); it replies with
  what's missing and the person texts again in full.
- **A reminder the parser misses goes to the chat model.** textbot tells that model it can't set
  reminders and must say so (`NO_REMINDERS` in textbot's `bot.py`); without that note the local
  model was seen writing a fake "Set #2" reply. Only a reply from the engine means something was set.
- **`/api/status` has no token**: any program on this Mac can read everyone's labels ("buy
  groceries"), and monitor-hub shows them to the tailnet. The page's sign-in protects `/api/me`,
  not this.
- No quiet hours; queued texts never expire (a text held by STOP goes out on START, however late).
- **When Messages is failing, texts are lost, not delayed.** notify answers the same (502) whether
  Messages refused a text or took too long over it, so the engine can't tell if it left, and
  doesn't risk sending it twice. If notify said which, the refused ones could be retried.
- **Clock changes.** Times are this Mac's local time. On the night clocks go back, something set
  between 1 and 2 AM can run an hour early; on the night they go forward, a 2:30 AM one runs at 3.
- The time is the model's reading of the text; code only checks it's real and not in the past.
  The "Set #N" reply says exactly what was set.
- Under launchd there is no terminal, so the `cli` input ends at once.
- The engine reads the model's key from `~/projects/harness/.env`.
