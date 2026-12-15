"""The subroutine engine: takes events from inputs and runs every pipeline an event is for.

    input (clock, cli, textbot) -> Event -> pipeline: trigger -> process -> output (print, reply, textbot)

A subroutine is one pipeline. There are two ways to make one: write it by hand in a JSON file
(see pipelines.example.json), or text for it (the "manage" process, which keeps it in the book).
However it was made it runs the same way, and where it is, is saved in the book after every run.
Run: python3 engine.py pipelines.example.json   (PORT sets the web port; default 8796)
"""
import json
import os
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

import ask
import catseye
import env
import health
import inputs
import manage
import orchestra
import outputs
import tools
import triggers
import web
from accounts import Accounts
from book import Book

LATE_MINUTES = 5       # a run later than this says so in its text
GRACE_MINUTES = 60     # a repeating pipeline missed by more than this is skipped until its next time
TRIES = 3              # a timed run that fails is tried again on the next minute, this many times in all
STUCK = timedelta(minutes=10)   # a text waiting this long in the outbox is reported by /health
GAVE_UP = 'I couldn\'t write your text "{label}": something kept going wrong. It was due now and won\'t be tried again.'
STOPPED = "Stopped. I won't text you anything until you text START."
STARTED = "Started again."


# Processes: turn the event into the text to send. None means there's nothing to say.

def template(config, event, engine):
    """{"type": "template", "text": "You said: {text}"}: fixed text; {time}, {text}, {source} are filled in."""
    return config["text"].format(time=event.at.strftime("%H:%M"), text=event.text, source=event.source)


PROCESSES = {"template": template, "ask": ask.ask, "manage": manage.manage}
# Each process in plain words, for the engine's page.
ABOUT = {"template": "Fixed words, the same every time.",
         "ask": "The model writes the words fresh on every run. It can look up the weather.",
         "manage": "Reads a text someone sent, and sets up, lists or cancels their subroutines."}


def kinds():
    """What GET /api/kinds answers: what a person can ask for by text, and the parts every pipeline is made of."""
    return {"by_text": manage.KINDS, "commands": manage.COMMANDS,
            "parts": {"trigger": triggers.ABOUT, "process": ABOUT, "output": outputs.ABOUT}}


class Pipeline:
    def __init__(self, name, record, output):
        self.name = name
        self.record = record          # its definition: an entry of the pipeline file, or a subroutine in the book
        self.trigger = record["trigger"]    # e.g. {"type": "daily", "at": "08:00"}
        self.process = record["process"]
        self.output = output                # an output object with send(text, event)
        self.state = record.setdefault("state", {})   # where it is: its next time, how many runs, the last one. Saved in the book.
        self.texted = "id" in record        # made by text (so it has a number and its owner can cancel it by text)

    @property
    def to(self):
        """The person its texts go to, if it texts anyone."""
        return self.record["output"].get("to")


def stamp(at):
    return at.isoformat(timespec="minutes")


def millis(at):
    """A time as milliseconds since 1970, which is what a web page wants. `at` is a datetime or its text."""
    if not at:
        return None
    return int((datetime.fromisoformat(at) if isinstance(at, str) else at).timestamp() * 1000)


def set_next(pipeline, due):
    """Note when a timed pipeline is next due. None means never again: it's done."""
    if due:
        pipeline.state["next"] = stamp(due)
    else:
        pipeline.state.update(next=None, done=True)


class Engine:
    def __init__(self, book, status, post=None, chat=orchestra.chat, now=datetime.now):
        self.book = book          # what's remembered between runs
        self.report = lambda name, data: None    # report(name, data) tells catseye something happened. main() sets the real one.
        self.status = status      # what /health reports
        self.post = post          # post(to, text): the real send, through textbot notify
        self.chat = chat          # chat(messages, tools, note): a model call, through orchestra
        self.use_tool = tools.run
        self.now = now
        self.output_types = outputs.OUTPUTS
        self.fixed = []           # pipelines from the pipeline file
        self.texted = {}          # id -> pipeline, for the subroutines in the book

    def pipelines(self):
        with self.book.lock:     # a text can add or cancel one while the clock is going through them
            return self.fixed + list(self.texted.values())

    # Building pipelines

    def load(self, config):
        """Build the pipelines from the file's contents, and the ones the book remembers."""
        for name in config["inputs"]:
            if name not in inputs.INPUTS:
                raise ValueError(f"unknown input {name!r}")
        names = [record["name"] for record in config["pipelines"]]
        for name in names:
            if name.startswith("#") or names.count(name) > 1:
                raise ValueError(f"pipeline {name!r}: each needs its own name, and one that doesn't start with # (those are made by text)")
        for record in config["pipelines"]:      # its state lives in the book, like a texted one's
            record["state"] = self.book.state_of(record["name"], record["trigger"])
        self.fixed = [self.build(record["name"], record) for record in config["pipelines"]]
        self.texted = {sub["id"]: self.build(f"#{sub['id']}", sub) for sub in self.book.subroutines}
        self.book.keep_states(names)            # also saves the first times build() worked out

    def build(self, name, record):
        """One pipeline from its definition. Fails on anything that can't work, naming the pipeline."""
        for part, known in (("process", PROCESSES), ("output", self.output_types)):
            if record[part].get("type") not in known:
                raise ValueError(f"pipeline {name!r}: unknown {part} type {record[part].get('type')!r}")
        try:
            triggers.check(record["trigger"])
        except ValueError as e:
            raise ValueError(f"pipeline {name!r}: {e}") from e
        pipeline = Pipeline(name, record, self.output_types[record["output"]["type"]](record["output"], name, self.book))
        if pipeline.trigger["type"] in triggers.TIMED and "next" not in pipeline.state:
            set_next(pipeline, triggers.next_time(pipeline.trigger, self.now()))
        return pipeline

    def make(self, owner, label, parts):
        """A new subroutine made by text: remembered in the book, and running from now."""
        with self.book.lock:
            sub = self.book.add(owner, label, parts)
            self.texted[sub["id"]] = self.build(f"#{sub['id']}", sub)
            self.book.save()     # build() worked out its first time
        self.report("subroutine_made", {"when": parts["trigger"]["type"], "writes": writes(parts["process"])})
        return sub

    def cancel(self, owner, sub_id):
        """Drop one of this person's subroutines, and any text from it that's still waiting to go."""
        with self.book.lock:
            sub = self.book.remove(owner, sub_id)
            if sub:
                self.texted.pop(sub["id"], None)
                self.book.unqueue(f"#{sub['id']}")
                self.status.forget(f"#{sub['id']}")
        if sub:
            self.report("subroutine_cancelled", {"when": sub["trigger"]["type"]})
        return sub

    def current(self, pipeline):
        """Whether this pipeline is still one of ours: a texted one can be cancelled while it runs."""
        return not pipeline.texted or self.texted.get(pipeline.record["id"]) is pipeline

    # Handling events

    def handle(self, event):
        """Start every pipeline this event is for. Each input calls this from its own thread."""
        self.status.saw(event)
        try:
            if event.source == "clock":
                for pipeline in self.pipelines():
                    self.tick(pipeline, event)
                if self.post:
                    outputs.deliver(self.book, self.post, self.now())
                with self.book.lock:
                    for sub in self.book.tidy():
                        self.texted.pop(sub["id"], None)
            elif not self.stop_or_start(event):
                for pipeline in self.pipelines():
                    if pipeline.trigger["type"] == "message" and triggers.message(pipeline.trigger, event):
                        self.run(pipeline, event)
        except Exception as e:     # an input's thread must survive anything
            print(f"engine error on a {event.source} event: {e!r}", file=sys.stderr, flush=True)

    def tick(self, pipeline, event):
        """Run a timed pipeline if the clock has reached its next time.

        Late is normal after the Mac slept or the engine was down. A one-time pipeline always runs,
        however late. A repeating one runs if it's within GRACE_MINUTES of a time it was due;
        anything older is skipped, so a week off doesn't send a week of forecasts.

        Its next time is only moved on at the moment its text is saved (see run), so stopping the
        engine at any point neither loses a run nor repeats one. A run that fails (the model is
        down, say) leaves it due, and it's tried again on the next minute, TRIES times in all.
        """
        with self.book.lock:
            due = pipeline.state.get("next")
            if not due or pipeline.to in self.book.stopped or datetime.fromisoformat(due) > event.at:
                return
            latest = datetime.fromisoformat(due)        # the most recent time it was due
            following = triggers.next_time(pipeline.trigger, latest)
            while following and following <= event.at:
                latest, following = following, triggers.next_time(pipeline.trigger, following)
            late = int((event.at - latest).total_seconds() // 60)
            if pipeline.trigger["type"] in triggers.REPEATING and late > GRACE_MINUTES:
                set_next(pipeline, following)
                pipeline.state["last"] = {"at": stamp(self.now()), "ok": True, "skipped": True}
                self.book.save()
                return
        note = f"(Late: this was due {latest.strftime('%a')} {triggers.clock_time(latest)}.) " if late > LATE_MINUTES else ""

        def move_on():
            set_next(pipeline, following)
            pipeline.state.pop("tries", None)

        if self.run(pipeline, event, note, move_on):
            return
        with self.book.lock:
            if not self.current(pipeline):
                return
            tries = pipeline.state.get("tries", 0) + 1
            if tries < TRIES:
                pipeline.state.update(next=stamp(latest), tries=tries)     # still due: tried again on the next minute
                pipeline.state.pop("done", None)
            else:
                move_on()                                # given up on, for this time
                if following is None:                    # a one-time pipeline never gets another go, so say so
                    self.status.forget(pipeline.name)    # it can't be "failing" for ever
                    if pipeline.to:
                        self.book.queue(pipeline.to, GAVE_UP.format(label=pipeline.record.get("label", pipeline.name)),
                                        pipeline.name, stamp(event.at))
            self.book.save()

    def run(self, pipeline, event, note="", move_on=None):
        """process -> output, once. A failure is recorded and reported by /health; it stops nothing else.
        Returns whether it worked.

        The process can take a while (a model call), and nothing is locked while it works. Then,
        in one step that nothing else can cut into: a timed pipeline's next time is moved on
        (`move_on`), its text is handed to its output, and both are saved in the same write.
        """
        self.status.started(pipeline.name)
        started, last = self.now(), {"ok": True}
        try:
            text = PROCESSES[pipeline.process["type"]](pipeline.process, event, self)
            with self.book.lock:
                if not self.current(pipeline):      # cancelled while it was working: nothing goes out
                    self.status.ran(pipeline.name, ok=True)
                    self.status.forget(pipeline.name)
                    return True
                if move_on:
                    move_on()
                if text is not None:
                    pipeline.output.send(note + text, event)
        except Exception as e:
            last = {"ok": False, "error": type(e).__name__}
            print(f"pipeline {pipeline.name!r} failed: {e!r}", file=sys.stderr, flush=True)
        with self.book.lock:
            last.update(at=stamp(self.now()), seconds=round((self.now() - started).total_seconds(), 1))
            pipeline.state.update(last=last, runs=pipeline.state.get("runs", 0) + 1)
            self.status.ran(pipeline.name, last["ok"])
            self.book.save()
        if pipeline.trigger["type"] in triggers.TIMED:     # not every text someone sends: only runs that were scheduled
            self.report("subroutine_ran", {"ok": last["ok"], "when": pipeline.trigger["type"],
                                           "writes": writes(pipeline.process), "late": bool(note)})
        return last["ok"]

    def stop_or_start(self, event):
        """STOP from a person holds every text to them until START. No model is involved.
        True if the message was one of those two words, from someone the engine texts or takes texts from."""
        word, person = event.text.strip().strip(".!").strip().lower(), event.sender
        with self.book.lock:
            known = person in self.book.stopped or any(
                p.to == person or (p.trigger["type"] == "message" and person in p.trigger.get("from", ()))
                for p in self.pipelines())
        if word not in ("stop", "start") or not event.reply or not known:
            return False
        self.book.stop(person, stopped=(word == "stop"))
        event.reply(STOPPED if word == "stop" else STARTED)
        return True

    # Reporting

    def health(self):
        """What GET /health answers."""
        now = self.now()
        with self.book.lock:
            def moving(person):     # a text reached them lately, so the others are only waiting their turn
                return any(r["to"] == person and r["result"] == "sent" and now - datetime.fromisoformat(r["at"]) <= STUCK
                           for r in self.book.recent)
            stuck = [i for i in self.book.outbox if i["to"] not in self.book.stopped
                     and now - datetime.fromisoformat(i["at"]) > STUCK and not moving(i["to"])]
            result = self.book.recent[-1]["result"] if self.book.recent else "sent"
            issues = [f"{len(stuck)} text(s) stuck in the outbox"] if stuck else []
            if self.book.trouble:
                issues.append(self.book.trouble)
            if result == outputs.UNKNOWN:
                issues.append("the last text may not have gone out")
            elif result != "sent":
                issues.append(f"the last text wasn't sent: {result}")
        return self.status.report(issues)

    def snapshot(self):
        """What GET /api/status answers: every subroutine and where it is. Times are milliseconds since 1970."""
        with self.book.lock:
            sending = {item["from"] for item in self.book.outbox}
            return {
                "now": millis(self.now()),
                "stopped": list(self.book.stopped),
                "subroutines": [self.where(p, sending) for p in self.pipelines()],
                "outbox": [{"to": i["to"], "from": i["from"], "state": i["state"], "since": millis(i["at"])} for i in self.book.outbox],
                "recent": [{**r, "at": millis(r["at"])} for r in self.book.recent],
            }

    def mine(self, account):
        """What GET /api/me answers: the signed-in person's own subroutines and texts, and nobody else's.
        An operator also gets the pipelines that belong to no one."""
        name = account["name"]
        with self.book.lock:
            sending = {item["from"] for item in self.book.outbox}
            rows = [(p, self.where(p, sending)) for p in self.pipelines()]
            return {
                "name": name, "now": millis(self.now()), "stopped": name in self.book.stopped,
                "can_text": any(p.process["type"] == "manage" and p.trigger.get("source") == "textbot"
                                and name in p.trigger.get("from", [name]) for p, _ in rows),
                "subroutines": [row for p, row in rows if name in (row["owner"], p.to)],
                "unowned": [row for p, row in rows if account.get("operator") and not row["owner"] and not p.to],
                "waiting": [{"from": i["from"], "since": millis(i["at"])} for i in self.book.outbox if i["to"] == name],
                "recent": [{"from": r["from"], "result": r["result"], "at": millis(r["at"])} for r in self.book.recent if r["to"] == name],
            }

    def where(self, pipeline, sending):
        state, last = pipeline.state, pipeline.state.get("last")
        if pipeline.name in self.status.running:
            stage = "processing"
        elif pipeline.name in sending:
            stage = "sending"
        elif state.get("done"):
            stage = "done"
        elif pipeline.to in self.book.stopped:
            stage = "stopped"
        else:
            stage = "waiting"
        return {
            "name": pipeline.name, "label": pipeline.record.get("label", pipeline.name),
            "owner": pipeline.record.get("owner"), "texted": pipeline.texted, "stage": stage,
            "trigger": {"type": pipeline.trigger["type"], "when": triggers.describe(pipeline.trigger), "next": millis(state.get("next"))},
            "process": pipeline.process["type"],
            "output": {"type": pipeline.record["output"]["type"], "to": pipeline.to},
            "runs": state.get("runs", 0),
            "last": last and {**last, "at": millis(last["at"])},
        }


def writes(process):
    """Who writes a pipeline's words, for catseye: "model" or "fixed"."""
    return "model" if process["type"] == "ask" else "fixed"


def main(path):
    home = Path(path).resolve().parent     # the book and the token sit beside the pipeline file
    config = json.loads(Path(path).read_text())
    token = env.load(home / "env").get("TEXTBOT_TOKEN", "")
    report = catseye.reporter()
    engine = Engine(Book(home / "book.json"), health.Status(uses_clock="clock" in config["inputs"]),
                    post=outputs.notifier(token) if token else None)
    engine.report = report
    engine.load(config)
    if not token and ("textbot" in config["inputs"] or any(p.to for p in engine.pipelines())):
        sys.exit(f"no TEXTBOT_TOKEN in {home / 'env'}: the engine and textbot share one token (see the README)")
    sources = {name: inputs.INPUTS[name]() for name in config["inputs"]}
    port = int(os.environ.get("PORT", "8796"))
    web.serve(port, {"/health": engine.health, "/api/status": engine.snapshot, "/api/kinds": kinds},
              {"/message": sources["textbot"].post} if "textbot" in sources else {}, token,
              web.Page(web.folder(Path(__file__).resolve().parent / "web"), Accounts(home / "accounts.json"),
                       {"/api/me": engine.mine}, report))
    for source in sources.values():
        threading.Thread(target=source.run, args=(engine.handle,), daemon=True).start()
    print(f"running {len(engine.pipelines())} pipelines; inputs: {', '.join(sources)}; "
          f"http://127.0.0.1:{port}/", file=sys.stderr, flush=True)
    threading.Event().wait()     # the inputs' threads do the work from here


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except KeyboardInterrupt:
        pass
