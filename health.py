"""What GET /health says, for monitor-hub: "ok", or "issues: <reason>" when the engine isn't doing its job.
No names or text in the answer: pipeline names may mention people.
"""
import threading
import time

BEHIND_SECONDS = 120      # no clock event for this long, with nothing running: the clock is stuck
LONG_RUN_SECONDS = 600    # one run going this long: the model or a tool is stuck


class Status:
    def __init__(self, uses_clock, now=time.time):
        self.uses_clock = uses_clock
        self.now = now
        self.last_beat = now()    # the last clock event or finished run; counted from start, so a fresh start reports ok
        self.running = {}         # pipeline -> when its run started
        self.failing = set()      # pipelines whose last run failed
        self.lock = threading.Lock()

    def saw(self, event):
        if event.source == "clock":
            with self.lock:
                self.last_beat = self.now()

    def started(self, pipeline):
        with self.lock:
            self.running[pipeline] = self.now()

    def ran(self, pipeline, ok):
        with self.lock:
            self.running.pop(pipeline, None)
            self.last_beat = self.now()     # the clock waits while it runs a pipeline, so a finished run counts as a beat
            (self.failing.discard if ok else self.failing.add)(pipeline)

    def forget(self, pipeline):
        """A pipeline that's gone or finished is no longer failing."""
        with self.lock:
            self.failing.discard(pipeline)

    def report(self, more=()):
        """`more` is any other issues to report (the engine adds texts stuck in the outbox)."""
        with self.lock:
            issues = []
            if self.uses_clock and not self.running and self.now() - self.last_beat > BEHIND_SECONDS:
                issues.append("clock fell behind")
            if any(self.now() - since > LONG_RUN_SECONDS for since in self.running.values()):
                issues.append("a run has been going over 10 minutes")
            if self.failing:
                issues.append(f"{len(self.failing)} pipeline(s) failed on their last run")
        issues += more
        return "issues: " + "; ".join(issues) if issues else "ok"
