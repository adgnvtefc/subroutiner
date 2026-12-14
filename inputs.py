"""Inputs: where events come from. Each has run(emit), which hands Events to the engine.

To add one: write a class with run(self, emit), and add it to INPUTS.
"""
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Optional


@dataclass
class Event:
    source: str      # the input it came from: "clock", "cli", "textbot"
    at: datetime     # when it happened (for the clock: the minute it marks)
    text: str = ""   # what was said, for inputs that carry a message
    sender: str = ""                    # who said it: the name textbot knows them by, or "cli"
    reply: Optional[Callable] = None    # reply(text) answers the sender, for inputs that can


class Clock:
    """Emits an event at the start of every minute."""

    def __init__(self, now=datetime.now, sleep=time.sleep):
        self.now = now        # swapped for a fake clock in tests
        self.sleep = sleep

    def run(self, emit):
        while True:
            minute = self.now().replace(second=0, microsecond=0) + timedelta(minutes=1)
            self.sleep(max(0, (minute - self.now()).total_seconds()))
            emit(Event("clock", minute))


class Cli:
    """Each line typed into the running engine is a message from "cli". Replies are printed."""

    def __init__(self, lines=sys.stdin, now=datetime.now):
        self.lines = lines
        self.now = now

    def run(self, emit):
        for line in self.lines:
            if line.strip():
                emit(Event("cli", self.now(), line.strip(), "cli", lambda text: print(text, flush=True)))


class Textbot:
    """Texts people send the bot. Nothing is polled: textbot offers each text it gets with
    POST /message {"from": name, "text": ...} and is answered {"reply": text or null}.
    A reply means a pipeline took the text, and textbot sends the reply. null means no pipeline
    wanted it: it's ordinary chat, and textbot answers it as it always has."""

    def __init__(self, now=datetime.now):
        self.now = now
        self.emit = None

    def run(self, emit):
        self.emit = emit     # nothing to wait for: the web server calls post() for each text

    def post(self, data):
        """One offered text. Returns (HTTP status, the JSON answer)."""
        try:
            sender, text = str(data["from"]).strip().lower(), str(data["text"]).strip()
        except (KeyError, TypeError):
            return 400, {"error": 'send JSON {"from": name, "text": message}'}
        if not sender or not text:
            return 400, {"error": "from and text can't be empty"}
        if self.emit is None:
            return 503, {"error": "the engine is still starting"}
        replies = []
        self.emit(Event("textbot", self.now(), text, sender, replies.append))   # runs the pipelines before it returns
        return 200, {"reply": "\n".join(replies) or None}


INPUTS = {"clock": Clock, "cli": Cli, "textbot": Textbot}
