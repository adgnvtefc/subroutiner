"""What the tests use in place of the real world: a clock that's set by hand, a model that says
what it's told to, an output that keeps what it was sent. Nothing real is called or texted.
"""
import copy
import json
from datetime import datetime, timedelta

import engine
from book import Book
from health import Status
from inputs import Event

START = datetime(2026, 12, 14, 9, 30)     # a Monday


class Recorder:
    """An output that keeps what it was sent, per test."""

    def __init__(self, config, name, book):
        self.sent = config.setdefault("sent", [])

    def send(self, text, event):
        self.sent.append(text)


class World:
    """An engine with a hand-set clock, a scripted model and a recording output ("record")."""

    def __init__(self, *pipelines, inputs=(), book=None, says=(), at=START):
        self.time = at             # when the engine starts
        self.asked = []            # every model call: (messages, tools)
        self.says = list(says)     # what the model answers, in order
        self.texts = []            # (to, text) for every text notify was asked to send
        self.statuses = []         # notify's answers, in order; 200 when it runs out
        self.engine = engine.Engine(book or Book(), Status(uses_clock=False), post=self.post, chat=self.chat, now=lambda: self.time)
        self.engine.output_types = dict(self.engine.output_types, record=Recorder)
        self.engine.load({"inputs": list(inputs), "pipelines": copy.deepcopy(list(pipelines))})   # a copy: runs write their state into it

    def chat(self, messages, tools=None, note=None):
        self.asked.append((messages, tools))
        answer = self.says.pop(0)
        if isinstance(answer, Exception):      # the model call fails
            raise answer
        return answer

    def post(self, to, text):
        self.texts.append((to, text))
        answer = self.statuses.pop(0) if self.statuses else 200     # 200: sent
        if isinstance(answer, Exception):
            raise answer
        return answer

    def clock(self, at=None, minutes=0):
        """Move the clock (to `at`, or on by `minutes`) and tell the engine, as the clock input would."""
        self.time = at or self.time.replace(second=0, microsecond=0)
        if minutes:
            self.time += timedelta(minutes=minutes)
        self.engine.handle(Event("clock", self.time))

    def message(self, text, sender="me", source="textbot"):
        """A message arrives. Returns the replies to it."""
        replies = []
        self.engine.handle(Event(source, self.time, text, sender, replies.append))
        return replies


def tool(name, **arguments):
    """A model answer that calls one tool."""
    return {"content": "", "tool_calls": [{"id": "call-1", "function": {"name": name, "arguments": json.dumps(arguments)}}]}


def says(text):
    """A model answer in plain words."""
    return {"content": text}


def record(name, trigger, process=None, output=None):
    """A pipeline's definition, with a recording output unless told otherwise."""
    return {"name": name, "trigger": trigger, "process": process or {"type": "template", "text": name},
            "output": output or {"type": "record"}}


BY_TEXT = record("by-text", {"type": "message", "source": "textbot", "from": ["me"]}, {"type": "manage"}, {"type": "reply"})
