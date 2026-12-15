"""The book: what the engine has to remember between runs, in one file (book.json).

- the subroutines people made by text: each one's trigger, process and output, and where it is
- where each pipeline from the pipeline file is (its next time, its runs), under its name
- the outbox: texts waiting to go out, so a restart never loses one and never sends one twice
- who has texted STOP
- the last few texts that went out (who and when, never the words)

A pipeline written by hand is defined in pipelines.json, and one made by text is defined here.
That is the only difference: where each one is, is kept here for both, so both are remembered
between runs in the same way. This file is the engine's own: don't edit it while the engine runs.
"""
import json
import os
import threading
from pathlib import Path

RECENT = 30      # how many past sends to remember
KEEP_DONE = 20   # how many finished one-time subroutines to keep for looking back


class Book:
    def __init__(self, path=None):
        """`path` is the file to keep everything in. None keeps it in memory only (tests)."""
        self.path = Path(path) if path else None
        self.lock = threading.RLock()     # the clock, textbot and the status page all use the book at once
        self.waits = {}                   # person -> the earliest time their next text may go (not saved)
        self.trouble = None               # why texts aren't going out, when textbot refuses them all (not saved)
        self.data = {"next_id": 1, "subroutines": [], "states": {}, "outbox": [], "stopped": [], "recent": []}
        if self.path and self.path.exists():
            self.data.update(json.loads(self.path.read_text()))
        # A text marked "sending" means the engine stopped in the middle of that send. It may have
        # gone out, so it's never sent again; it's noted as unknown instead.
        for item in [i for i in self.outbox if i["state"] == "sending"]:
            self.finish(item, "unknown", item["at"])

    subroutines = property(lambda self: self.data["subroutines"])
    outbox = property(lambda self: self.data["outbox"])
    stopped = property(lambda self: self.data["stopped"])
    recent = property(lambda self: self.data["recent"])

    def save(self):
        """Write the file whole, then swap it in, so a crash mid-write leaves the old file intact."""
        if not self.path:
            return
        with self.lock:
            tmp = self.path.with_suffix(".tmp")
            with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                json.dump(self.data, f, indent=1)
                f.flush()
                os.fsync(f.fileno())     # on the disk before it replaces the old one, so a power cut can't leave half a file
            os.replace(tmp, self.path)

    # Subroutines made by text

    def add(self, owner, label, parts):
        """Keep a new subroutine. `parts` is its {"trigger", "process", "output"}. Returns it, with its id."""
        with self.lock:
            sub = {"id": self.data["next_id"], "owner": owner, "label": label, **parts, "state": {}}
            self.data["next_id"] += 1
            self.subroutines.append(sub)
            self.save()
            return sub

    def remove(self, owner, sub_id):
        """Drop one of this person's subroutines. Returns it, or None if they have no such one."""
        with self.lock:
            for sub in self.subroutines:
                if sub["id"] == sub_id and sub["owner"] == owner:
                    self.subroutines.remove(sub)
                    self.save()
                    return sub
            return None

    def mine(self, owner):
        """This person's subroutines that still have something to do."""
        with self.lock:
            return [s for s in self.subroutines if s["owner"] == owner and not s["state"].get("done")]

    def tidy(self):
        """Forget the oldest finished subroutines beyond the last few. Returns the ones forgotten."""
        with self.lock:
            old = [s for s in self.subroutines if s["state"].get("done")][:-KEEP_DONE]
            for sub in old:
                self.subroutines.remove(sub)
            if old:
                self.save()
            return old

    # Pipelines from the pipeline file

    def state_of(self, name, trigger):
        """Where a pipeline from the pipeline file is, kept under its name. If its trigger was
        edited since, the old next time means nothing, so it starts afresh."""
        with self.lock:
            kept = self.data["states"].get(name)
            if not kept or kept["trigger"] != trigger:
                kept = self.data["states"][name] = {"trigger": trigger, "state": {}}
            return kept["state"]

    def keep_states(self, names):
        """Forget the pipelines that are no longer in the pipeline file."""
        with self.lock:
            self.data["states"] = {name: kept for name, kept in self.data["states"].items() if name in names}
            self.save()

    # STOP and START

    def stop(self, person, stopped=True):
        with self.lock:
            if stopped and person not in self.stopped:
                self.stopped.append(person)
            if not stopped and person in self.stopped:
                self.stopped.remove(person)
            self.save()

    # The outbox

    def queue(self, to, text, source, at):
        """Put a text in the outbox. `source` is the pipeline it's from; `at` is when, as text."""
        with self.lock:
            self.outbox.append({"to": to, "text": text, "from": source, "at": at, "state": "queued"})
            self.save()

    def unqueue(self, source):
        """Drop the texts from one pipeline that are still waiting (not one that's being sent right now)."""
        with self.lock:
            self.data["outbox"] = [i for i in self.outbox if not (i["from"] == source and i["state"] == "queued")]
            self.save()

    def ready(self, now):
        """The oldest waiting text for each person who can get one now. A person whose oldest
        text is being sent this moment gets nothing more until that's settled."""
        with self.lock:
            first = {}
            for item in self.outbox:
                first.setdefault(item["to"], item)
            return [i for i in first.values() if i["state"] == "queued" and i["to"] not in self.stopped
                    and self.waits.get(i["to"], now) <= now]

    def mark(self, item, state):
        with self.lock:
            item["state"] = state
            self.save()

    def finish(self, item, result, at):
        """Take a text out of the outbox and note how it ended: "sent", "unknown", or why it failed."""
        with self.lock:
            self.outbox.remove(item)
            self.recent.append({"to": item["to"], "from": item["from"], "result": result, "at": at})
            del self.recent[:-RECENT]
            self.save()
