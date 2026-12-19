"""The book: everything the engine remembers, in one file (book.json) that only this account can read.

    {"next": 4,                    the number the next reminder gets
     "stopped": ["ana"],           people who texted STOP: nothing is sent to them until START
     "reminders": [{
        "id": 3,
        "owner": "ana",            who it texts: whoever sent the message that made it, never the model's choice
        "session": "2026-12-...",  its session in the owner's symphony in orchestra: where it was made, and
                                   where every later change to it is talked through. null for one made
                                   on the page, until its owner first texts about it
        "entries": [...],          what it sends and when (reminder.py). Empty until the owner says yes
        "draft": [...] or null,    new entries the agent wrote that the owner hasn't said yes to yet
        "shown": true,             whether the owner has been shown that draft: yes can't come before it
        "cancelled": false,
        "made": "2026-12-15T21:04",
        "sent": [{"at", "text", "result"}]    the last few texts it sent, and how each went
     }]}

Each entry in "entries" also has "last": the latest of its times that has been dealt with, so no
time is ever sent twice; and "sending", only while a text is on its way out.
"""
import json
import threading
from pathlib import Path

import env


class Book:
    def __init__(self, path=None):
        """`path` is the file to keep everything in. None keeps it in memory only (tests)."""
        self.path = Path(path) if path else None
        self.lock = threading.RLock()     # held around every read-then-change, so two threads can't interleave
        self.data = {"next": 1, "stopped": [], "reminders": []}
        if self.path and self.path.exists():
            self.data.update(json.loads(self.path.read_text()))

    def save(self):
        """Write the file whole, then swap it in, so a crash mid-write leaves the old file intact."""
        if self.path:
            env.write(self.path, json.dumps(self.data, indent=1))

    def add(self, owner, session, made):
        """A new reminder with nothing in it yet. Returns it."""
        made_one = {"id": self.data["next"], "owner": owner, "session": session, "entries": [], "draft": None,
                    "shown": False, "cancelled": False, "made": made, "sent": []}
        self.data["next"] += 1
        self.data["reminders"].append(made_one)
        return made_one

    def by_session(self, session):
        """The reminder that belongs to this session, or None."""
        return next((r for r in self.data["reminders"] if r["session"] == session), None)

    def of(self, owner):
        """This person's reminders, oldest first."""
        return [r for r in self.data["reminders"] if r["owner"] == owner]
