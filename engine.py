"""The subroutine engine: takes events from inputs and runs every pipeline an event is for.

    input (clock, cli, textbot) -> Event -> pipeline: trigger -> process -> output (print, reply, textbot)

A subroutine is one pipeline. Some are written by hand in a JSON file (see pipelines.example.json);
the rest are made by text (the "manage" process) and kept in the book, next to that file.
Run: python3 engine.py pipelines.example.json   (PORT sets the web port; default 8796)
"""
import json
import os
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

import ask
import env
import health
import inputs
import manage
import orchestra
import outputs
import tools
import triggers
import web
from book import Book

LATE_MINUTES = 5       # a run later than this says so in its text
GRACE_MINUTES = 60     # a repeating pipeline missed by more than this is skipped until its next time
TRIES = 3              # a timed run that fails is tried again on the next minute, this many times in all
STUCK = timedelta(minutes=10)   # a text waiting this long in the outbox is reported by /health
STOPPED = "Stopped. I won't text you anything until you text START."
STARTED = "Started again."


# Processes: turn the event into the text to send. None means there's nothing to say.

def template(config, event, engine):
    """{"type": "template", "text": "You said: {text}"}: fixed text; {time}, {text}, {source} are filled in."""
    return config["text"].format(time=event.at.strftime("%H:%M"), text=event.text, source=event.source)


PROCESSES = {"template": template, "ask": ask.ask, "manage": manage.manage}


class Pipeline:
    def __init__(self, name, record, output):
        self.name = name
        self.record = record          # its definition: an entry of the pipeline file, or a subroutine in the book
        self.trigger = record["trigger"]    # e.g. {"type": "daily", "at": "08:00"}
        self.process = record["process"]
        self.output = output                # an output object with send(text, event)
        self.state = record.setdefault("state", {})   # where it is: its next time, how many runs, the last one
        self.texted = "id" in record        # made by text, so its state is saved in the book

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
        self.fixed = [self.build(record["name"], record) for record in config["pipelines"]]
        self.texted = {sub["id"]: self.build(f"#{sub['id']}", sub) for sub in self.book.subroutines}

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
            return sub

    def cancel(self, owner, sub_id):
        with self.book.lock:
            sub = self.book.remove(owner, sub_id)
            if sub:
                self.texted.pop(sub["id"], None)
                self.status.forget(f"#{sub['id']}")
            return sub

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
                self.book.tidy()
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
        A run that fails (the model is down, say) is tried again on the next minute, up to TRIES times.
        """
        due = pipeline.state.get("next")
        if not due or pipeline.to in self.book.stopped or datetime.fromisoformat(due) > event.at:
            return
        latest = datetime.fromisoformat(due)        # the most recent time it was due
        following = triggers.next_time(pipeline.trigger, latest)
        while following and following <= event.at:
            latest, following = following, triggers.next_time(pipeline.trigger, following)
        # Its next time is moved on before it runs, and saved with its text: stopping mid-run can't run it twice.
        set_next(pipeline, following)
        late = int((event.at - latest).total_seconds() // 60)
        if pipeline.trigger["type"] in triggers.REPEATING and late > GRACE_MINUTES:
            pipeline.state["last"] = {"at": stamp(self.now()), "ok": True, "skipped": True}
            self.saved(pipeline)
            return
        note = f"(Late: this was due {latest.strftime('%a')} {triggers.clock_time(latest)}.) " if late > LATE_MINUTES else ""
        tries = pipeline.state.pop("tries", 0) + 1
        if not self.run(pipeline, event, note):
            if tries < TRIES:
                pipeline.state.update(next=stamp(latest), tries=tries)     # due again on the next minute
                pipeline.state.pop("done", None)
            elif pipeline.state.get("done"):
                self.status.forget(pipeline.name)     # it will never run again, so it can't be "failing" for ever
            self.saved(pipeline)

    def run(self, pipeline, event, note=""):
        """process -> output, once. A failure is recorded and reported by /health; it stops nothing else.
        Returns whether it worked."""
        self.status.started(pipeline.name)
        started, last = self.now(), {"ok": True}
        try:
            text = PROCESSES[pipeline.process["type"]](pipeline.process, event, self)
            if text is not None:
                pipeline.output.send(note + text, event)
        except Exception as e:
            last = {"ok": False, "error": type(e).__name__}
            print(f"pipeline {pipeline.name!r} failed: {e!r}", file=sys.stderr, flush=True)
        last.update(at=stamp(self.now()), seconds=round((self.now() - started).total_seconds(), 1))
        pipeline.state.update(last=last, runs=pipeline.state.get("runs", 0) + 1)
        self.status.ran(pipeline.name, last["ok"])
        self.saved(pipeline)
        return last["ok"]

    def saved(self, pipeline):
        if pipeline.texted:
            self.book.save()

    def stop_or_start(self, event):
        """STOP from a person holds every text to them until START. No model is involved.
        True if the message was one of those two words, from someone the engine texts."""
        word, person = event.text.strip().lower(), event.sender
        texts_them = person in self.book.stopped or any(p.to == person for p in self.pipelines())
        if word not in ("stop", "start") or not event.reply or not texts_them:
            return False
        self.book.stop(person, stopped=(word == "stop"))
        event.reply(STOPPED if word == "stop" else STARTED)
        return True

    # Reporting

    def health(self):
        """What GET /health answers."""
        now = self.now()
        with self.book.lock:
            stuck = [i for i in self.book.outbox
                     if i["to"] not in self.book.stopped and now - datetime.fromisoformat(i["at"]) > STUCK]
            refused = self.book.recent and self.book.recent[-1]["result"] not in ("sent", "unknown") and self.book.recent[-1]["result"]
        return self.status.report(([f"{len(stuck)} text(s) stuck in the outbox"] if stuck else [])
                                  + ([f"the last text wasn't sent: {refused}"] if refused else []))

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


def main(path):
    home = Path(path).resolve().parent     # the book and the token sit beside the pipeline file
    config = json.loads(Path(path).read_text())
    token = env.load(home / "env").get("TEXTBOT_TOKEN", "")
    engine = Engine(Book(home / "book.json"), health.Status(uses_clock="clock" in config["inputs"]),
                    post=outputs.notifier(token) if token else None)
    engine.load(config)
    if not token and ("textbot" in config["inputs"] or any(p.to for p in engine.pipelines())):
        sys.exit(f"no TEXTBOT_TOKEN in {home / 'env'}: the engine and textbot share one token (see the README)")
    sources = {name: inputs.INPUTS[name]() for name in config["inputs"]}
    port = int(os.environ.get("PORT", "8796"))
    web.serve(port, {"/health": engine.health, "/api/status": engine.snapshot},
              {"/message": sources["textbot"].post} if "textbot" in sources else {}, token)
    for source in sources.values():
        threading.Thread(target=source.run, args=(engine.handle,), daemon=True).start()
    print(f"running {len(engine.pipelines())} pipelines; inputs: {', '.join(sources)}; "
          f"http://127.0.0.1:{port}/health", file=sys.stderr, flush=True)
    threading.Event().wait()     # the inputs' threads do the work from here


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except KeyboardInterrupt:
        pass
