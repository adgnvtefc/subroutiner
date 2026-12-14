"""Inputs: each runs in its own thread and hands Events to the engine with emit(event).

To add one: write a class with run(self, emit), and add it to INPUTS.
"""
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass
class Event:
    source: str      # the input it came from: "clock", "cli", ...
    at: datetime     # when it happened (for the clock: the minute it marks)
    text: str = ""   # what was said, for inputs that carry a message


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
    """Each line typed into the running engine is a message."""

    def __init__(self, lines=sys.stdin, now=datetime.now):
        self.lines = lines
        self.now = now

    def run(self, emit):
        for line in self.lines:
            if line.strip():
                emit(Event("cli", self.now(), line.strip()))


INPUTS = {"clock": Clock, "cli": Cli}
