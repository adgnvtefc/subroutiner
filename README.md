# subroutiner

Runs subroutines: pipelines of **trigger → process → output**, fed by inputs. A subroutine can be
written in the pipeline file, or made by texting the bot:

> remind me at 10 pm tomorrow to buy groceries
> text me every morning at 8 am the weather forecast for new york city
> what do i have scheduled · cancel #2 · STOP

| File | Its job |
|---|---|
| `engine.py` | Loads the pipelines and runs each one whose trigger matches an event. Start here. |
| `inputs.py` | Where events come from: `clock` (every minute), `cli` (typed lines), `textbot` (texts people send the bot). |
| `triggers.py` | When a pipeline runs: `message`, `once` (a date and time), `daily` (a time, on some or all days). |
| `manage.py` | The `manage` process: reads one text with the model and makes, lists or cancels the sender's subroutines. |
| `ask.py`, `tools.py` | The `ask` process: the model writes the text each run, and may use a tool (`weather`). |
| `outputs.py` | Where text goes: `print`, `reply` (back to the sender), `textbot` (a text, through the outbox). |
| `book.py` | What's kept between runs, in `book.json`: texted subroutines, the outbox, who said STOP. |
| `orchestra.py` | The one place a model is called, through orchestra's gateway. |
| `web.py`, `health.py`, `env.py` | The local web server, `/health`, and reading `KEY=value` files. |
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
- `POST /message`: for textbot only; needs the shared token.

## Data

`~/.subroutiner/` (owner-only):

- `pipelines.json`: the hand-written pipelines and which inputs are on.
- `book.json`: texted subroutines, the outbox, who said STOP. It holds what people asked to be reminded of.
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
- **No catseye events** yet.
- **One text only.** The engine can't ask a follow-up question ("what time?"); it replies with
  what's missing and the person texts again in full.
- **A reminder the parser misses goes to the chat model.** textbot tells that model it can't set
  reminders and must say so (`NO_REMINDERS` in textbot's `bot.py`); without that note the local
  model was seen writing a fake "Set #2" reply. Only a reply from the engine means something was set.
- **`/api/status` has no token**: any program on this Mac can read the labels ("buy groceries"),
  and monitor-hub shows them to the tailnet.
- No quiet hours; queued texts never expire (a text held by STOP goes out on START, however late).
- **When Messages is failing, texts are lost, not delayed.** notify answers the same (502) whether
  Messages refused a text or took too long over it, so the engine can't tell if it left, and
  doesn't risk sending it twice. If notify said which, the refused ones could be retried.
- **Clock changes.** Times are this Mac's local time. On the night clocks go back, something set
  between 1 and 2 AM can run an hour early; on the night they go forward, a 2:30 AM one runs at 3.
- The time is the model's reading of the text; code only checks it's real and not in the past.
  The "Set #N" reply says exactly what was set.
- Hand-written pipelines keep nothing between runs: one missed while the engine was down is skipped.
- Under launchd there is no terminal, so the `cli` input ends at once.
- The engine reads the model's key from `~/projects/harness/.env`.
