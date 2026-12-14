"""Tests: a fake clock and a recording output. Nothing real is sent.
Run: python3 -m unittest
"""
import json
import unittest
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

import engine
from health import Status, serve
from inputs import Cli, Clock, Event

HERE = Path(__file__).resolve().parent


class Recorder:
    """A fake output that keeps what it was sent."""
    sent = []

    def __init__(self, config):
        pass

    def send(self, text):
        Recorder.sent.append(text)


def build(*pipelines):
    Recorder.sent = []
    return engine.load({"inputs": [], "pipelines": list(pipelines)}, output_types={"record": Recorder})


WORKOUT = {"name": "workout", "trigger": {"type": "daily", "at": "08:00"},
           "process": {"type": "template", "text": "Time to work out."}, "output": {"type": "record"}}
ECHO = {"name": "echo", "trigger": {"type": "message", "source": "cli", "contains": "hi"},
        "process": {"type": "template", "text": "{time} {source}: {text}"}, "output": {"type": "record"}}


class TestPipelines(unittest.TestCase):
    def test_daily_fires_only_at_its_minute(self):
        pipelines = build(WORKOUT)
        for minute in (7 * 60 + 59, 8 * 60, 8 * 60 + 1):
            engine.handle(pipelines, Event("clock", datetime(2026, 12, 14) + timedelta(minutes=minute)), Status(uses_clock=False))
        self.assertEqual(Recorder.sent, ["Time to work out."])

    def test_message_matches_source_and_text(self):
        pipelines = build(ECHO)
        at = datetime(2026, 12, 14, 9, 30)
        engine.handle(pipelines, Event("cli", at, "Oh HI there"), Status(uses_clock=False))
        engine.handle(pipelines, Event("cli", at, "bye"), Status(uses_clock=False))
        engine.handle(pipelines, Event("textbot", at, "hi"), Status(uses_clock=False))
        self.assertEqual(Recorder.sent, ["09:30 cli: Oh HI there"])

    def test_one_failing_pipeline_does_not_stop_others(self):
        broken = dict(ECHO, name="broken", process={"type": "template", "text": "{nope}"})
        pipelines = build(broken, ECHO)
        engine.handle(pipelines, Event("cli", datetime(2026, 12, 14, 9, 30), "hi"), Status(uses_clock=False))
        self.assertEqual(Recorder.sent, ["09:30 cli: hi"])

    def test_unknown_type_fails_at_load_naming_the_pipeline(self):
        with self.assertRaisesRegex(ValueError, "'workout': unknown output type 'sms'"):
            build(dict(WORKOUT, output={"type": "sms"}))

    def test_example_file_loads(self):
        config = json.loads((HERE / "pipelines.example.json").read_text())
        self.assertEqual(len(engine.load(config)), 2)


class TestHealth(unittest.TestCase):
    def test_ok_then_clock_behind_then_ok(self):
        now = [1000.0]
        status = Status(uses_clock=True, now=lambda: now[0])
        self.assertEqual(status.report(), "ok")
        now[0] += 121
        self.assertEqual(status.report(), "issues: clock fell behind")
        status.saw(Event("clock", datetime(2026, 12, 14, 8, 0)))
        self.assertEqual(status.report(), "ok")

    def test_failed_pipeline_reported_until_it_succeeds(self):
        status = Status(uses_clock=False)
        pipelines = build(dict(ECHO, process={"type": "template", "text": "{nope}"}))
        engine.handle(pipelines, Event("cli", datetime(2026, 12, 14, 9, 30), "hi"), status)
        self.assertEqual(status.report(), "issues: 1 pipeline(s) failed on their last run")
        status.ran("echo", ok=True)
        self.assertEqual(status.report(), "ok")

    def test_health_over_http(self):
        server = serve(Status(uses_clock=False), 0)   # port 0: any free port
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/health"
            with urllib.request.urlopen(url, timeout=3) as r:
                self.assertEqual((r.status, r.read()), (200, b"ok"))
        finally:
            server.shutdown()


class Stop(Exception):
    pass


class TestInputs(unittest.TestCase):
    def test_clock_emits_each_minute_start(self):
        now = [datetime(2026, 12, 14, 7, 58, 30)]
        events = []

        def emit(event):
            events.append(event)
            if len(events) == 3:
                raise Stop

        def sleep(seconds):
            now[0] += timedelta(seconds=seconds)

        with self.assertRaises(Stop):
            Clock(now=lambda: now[0], sleep=sleep).run(emit)
        self.assertEqual([e.at.strftime("%H:%M:%S") for e in events], ["07:59:00", "08:00:00", "08:01:00"])

    def test_cli_emits_non_empty_lines(self):
        events = []
        Cli(lines=["hello\n", "\n", "  there \n"], now=lambda: datetime(2026, 12, 14)).run(events.append)
        self.assertEqual([e.text for e in events], ["hello", "there"])


if __name__ == "__main__":
    unittest.main()
