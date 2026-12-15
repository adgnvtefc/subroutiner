"""What the tests use in place of the outside world: a clock they set, an orchestra whose
"agent" does what the test scripted, and a textbot that only remembers what it was asked to send."""
from datetime import datetime

from book import Book
from engine import Engine

START = datetime(2026, 12, 14, 9, 0)     # a Monday morning


class FakeOrchestra:
    """Each turn, the agent does the next thing in `script`: a string is something it says with
    no tool; a list of (tool, arguments) is tools it uses, through the engine exactly as
    tools.py would; an Exception is orchestra failing; "cut_off" is a reply that was cut off."""

    def __init__(self):
        self.engine, self.script, self.sorts = None, [], []
        self.asked, self.turns, self.notes, self.results = [], [], [], []

    def ask(self, messages):
        self.asked.append(messages)
        said = self.sorts.pop(0)
        if isinstance(said, Exception):
            raise said
        return said

    def start(self, person, message):
        return self.turn(person, f"session-{len({t[1] for t in self.turns}) + 1}", message)

    def turn(self, person, session, message):
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        self.turns.append((person, session, message))
        if step == "cut_off":
            return {"session": session, "answer": "", "outcome": "cut_off"}
        if isinstance(step, str):
            return {"session": session, "answer": step, "outcome": "answered"}
        self.results += [self.engine.tool(session, person, tool, arguments) for tool, arguments in step]
        return {"session": session, "answer": "(not sent)", "outcome": "answered"}

    def note(self, person, session, text):
        self.notes.append((session, text))


class World:
    def __init__(self, path=None, linked=True):
        self.at, self.sent, self.results = START, [], []     # results: what the next sends answer ("sent" when empty)
        self.orchestra = FakeOrchestra()
        self.engine = Engine(Book(path), send=self.send if linked else None, asks=self.orchestra, now=lambda: self.at)
        self.orchestra.engine = self.engine

    def send(self, to, text, note):
        self.sent.append((to, text, note["reminder"]))
        return self.results.pop(0) if self.results else "sent"

    def minutes(self, count):
        """Let `count` minutes pass, ticking at each one."""
        from datetime import timedelta
        for _ in range(count):
            self.at += timedelta(minutes=1)
            self.engine.tick()

    def set(self, person, entries, session=None):
        """A reminder that `person` asked for and said yes to. Returns it."""
        session = session or f"made-{len(self.engine.book.data['reminders']) + 1}"
        self.engine.tool(session, person, "set_reminder", {"entries": entries})
        mine = self.engine.book.by_session(session)
        self.engine.show(mine)
        self.engine.tool(session, person, "confirm_reminder", {})
        self.engine.acts.clear()
        self.orchestra.notes.clear()
        return mine


def daily(text="stretch", time="09:05", days=("mon", "tue", "wed", "thu", "fri", "sat", "sun")):
    return {"text": text, "time": time, "days": list(days)}


def once(text="call the dentist", time="15:30", date="2026-12-17"):
    return {"text": text, "time": time, "date": date}
