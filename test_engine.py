"""Tests for the engine: triggers, late and missed runs, STOP, health, inputs.
Run: python3 -m unittest      (every test file; nothing real is called or texted)
"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import engine
import triggers
from book import Book
from fakes import BY_TEXT, START, World, record, tool
from health import Status
from inputs import Cli, Clock, Event, Textbot

HERE = Path(__file__).resolve().parent
DAILY = {"type": "daily", "at": "08:00"}
ECHO = record("echo", {"type": "message", "source": "cli", "contains": "hi"}, {"type": "template", "text": "{time} {source}: {text}"})


def sent(world, name):
    return next(p for p in world.engine.pipelines() if p.name == name).record["output"]["sent"]


class TestTriggers(unittest.TestCase):
    def test_daily_fires_only_at_its_minute(self):
        world = World(record("workout", DAILY))
        for minute in (7 * 60 + 59, 8 * 60, 8 * 60 + 1):
            world.clock(datetime(2026, 12, 15) + timedelta(minutes=minute))
        self.assertEqual(sent(world, "workout"), ["workout"])

    def test_daily_on_some_days_only(self):
        world = World(record("gym", {"type": "daily", "at": "08:00", "days": ["wed", "fri"]}))
        for day in range(14, 21):                     # Monday to Sunday
            world.clock(datetime(2026, 12, day, 8, 0))
        self.assertEqual(sent(world, "gym"), ["gym", "gym"])

    def test_once_fires_one_time_and_is_done(self):
        world = World(record("call", {"type": "once", "at": "2026-12-14T10:00"}))
        for minute in (29, 30, 31):
            world.clock(datetime(2026, 12, 14, 9, 30) + timedelta(minutes=minute))
        self.assertEqual(sent(world, "call"), ["call"])
        self.assertEqual(world.engine.snapshot()["subroutines"][0]["stage"], "done")

    def test_message_matches_source_text_and_sender(self):
        world = World(ECHO, record("mine", {"type": "message", "source": "textbot", "from": ["me"]}))
        world.message("Oh HI there", source="cli")
        world.message("bye", source="cli")
        world.message("hi", source="textbot", sender="someone")
        world.message("hi", source="textbot", sender="me")
        self.assertEqual(sent(world, "echo"), ["09:30 cli: Oh HI there"])
        self.assertEqual(sent(world, "mine"), ["mine"])

    def test_one_failing_pipeline_does_not_stop_others(self):
        world = World(dict(ECHO, name="broken", process={"type": "template", "text": "{nope}"}), ECHO)
        world.message("hi", source="cli")
        self.assertEqual(sent(world, "echo"), ["09:30 cli: hi"])
        self.assertEqual(world.engine.snapshot()["subroutines"][0]["last"]["error"], "KeyError")

    def test_what_cannot_work_fails_at_load_naming_the_pipeline(self):
        for change, message in ((dict(output={"type": "sms"}), "'workout': unknown output type 'sms'"),
                                (dict(process={"type": "magic"}), "'workout': unknown process type 'magic'"),
                                (dict(trigger={"type": "daily", "at": "8am"}), "'workout': "),
                                (dict(trigger={"type": "daily", "at": "08:00", "days": ["someday"]}), "'workout': days"),
                                (dict(trigger={"type": "weekly"}), "'workout': unknown trigger type 'weekly'")):
            with self.assertRaisesRegex(ValueError, message):
                World(dict(record("workout", DAILY), **change))
        with self.assertRaisesRegex(ValueError, "unknown input 'pigeon'"):
            World(inputs=["pigeon"])

    def test_example_file_loads(self):
        config = json.loads((HERE / "pipelines.example.json").read_text())
        self.assertEqual(len(World(*config["pipelines"], inputs=config["inputs"]).engine.pipelines()), 2)

    def test_describe(self):
        self.assertEqual(triggers.describe(DAILY), "every day at 8:00 AM")
        self.assertEqual(triggers.describe({"type": "daily", "at": "17:05", "days": ["fri", "mon"]}), "every Mon, Fri at 5:05 PM")
        self.assertEqual(triggers.describe({"type": "once", "at": "2026-12-15T22:00"}), "on Tue Dec 15 at 10:00 PM")
        self.assertEqual(triggers.describe({"type": "daily", "at": "07:30", "days": ["fri", "thu", "wed", "tue", "mon"]}), "every weekday at 7:30 AM")


class TestLateAndMissed(unittest.TestCase):
    """The Mac sleeps and the engine restarts, so the clock can jump past a time something was due."""

    def test_a_one_time_run_is_never_dropped_and_says_it_is_late(self):
        world = World(record("call", {"type": "once", "at": "2026-12-14T10:00"}))
        world.clock(datetime(2026, 12, 17, 7, 15))          # three days later
        self.assertEqual(sent(world, "call"), ["(Late: this was due Mon 10:00 AM.) call"])
        world.clock(minutes=1)
        self.assertEqual(len(sent(world, "call")), 1)

    def test_a_few_minutes_late_is_not_called_late(self):
        world = World(record("call", {"type": "once", "at": "2026-12-14T10:00"}))
        world.clock(datetime(2026, 12, 14, 10, 4))
        self.assertEqual(sent(world, "call"), ["call"])

    def test_a_repeating_run_within_the_hour_still_goes_marked_late(self):
        world = World(record("workout", DAILY))
        world.clock(datetime(2026, 12, 15, 8, 40))
        self.assertEqual(sent(world, "workout"), ["(Late: this was due Tue 8:00 AM.) workout"])

    def test_a_repeating_run_missed_by_more_is_skipped_once_not_sent_for_each_day(self):
        world = World(record("workout", DAILY))
        world.clock(datetime(2026, 12, 18, 12, 0))          # off for four days, back at noon
        self.assertEqual(sent(world, "workout"), [])
        row = world.engine.snapshot()["subroutines"][0]
        self.assertTrue(row["last"]["skipped"])
        self.assertEqual(row["trigger"]["next"], engine.millis(datetime(2026, 12, 19, 8, 0)))
        world.clock(datetime(2026, 12, 19, 8, 0))
        self.assertEqual(sent(world, "workout"), ["workout"])

    def test_back_just_after_a_missed_time_runs_that_one_only(self):
        world = World(record("workout", DAILY))
        world.clock(datetime(2026, 12, 18, 8, 2))           # days off, back two minutes after today's time
        self.assertEqual(sent(world, "workout"), ["workout"])


class TestRemembering(unittest.TestCase):
    def test_a_texted_subroutine_survives_a_restart_and_keeps_its_time(self):
        path = Path(tempfile.mkdtemp()) / "book.json"
        first = World(BY_TEXT, book=Book(path), says=[tool("schedule", repeat="once", date="2026-12-14", time="22:00", say="Reminder: buy groceries", label="buy groceries")])
        self.assertIn("Set #1", first.message("remind me at 10 pm to buy groceries")[0])
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        second = World(BY_TEXT, book=Book(path))             # the engine starts again, a day late
        second.clock(datetime(2026, 12, 15, 9, 0))
        second.clock(minutes=1)
        self.assertEqual(second.texts, [("me", "(Late: this was due Mon 10:00 PM.) Reminder: buy groceries")])
        self.assertEqual(Book(path).mine("me"), [])          # done, so no longer one of theirs to list
        self.assertEqual(Book(path).data["next_id"], 2)

    # A pipeline written by hand is remembered in the same book, by the same rules.

    def test_a_hand_written_pipeline_missed_while_the_engine_was_off_runs_late(self):
        path = Path(tempfile.mkdtemp()) / "book.json"
        World(record("workout", DAILY), book=Book(path))     # started Monday 9:30, so it's next due Tuesday 8:00
        second = World(record("workout", DAILY), book=Book(path), at=datetime(2026, 12, 15, 8, 20))   # off at 8:00, back at 8:20
        second.clock(minutes=1)
        self.assertEqual(sent(second, "workout"), ["(Late: this was due Tue 8:00 AM.) workout"])
        second.clock(minutes=1)
        self.assertEqual(len(sent(second, "workout")), 1)    # once, not again
        self.assertEqual(Book(path).data["states"]["workout"]["state"]["next"], "2026-12-16T08:00")

    def test_a_hand_written_one_time_pipeline_that_ran_does_not_run_again_after_a_restart(self):
        path = Path(tempfile.mkdtemp()) / "book.json"
        once = record("call", {"type": "once", "at": "2026-12-14T10:00"})
        first = World(once, book=Book(path))
        first.clock(datetime(2026, 12, 14, 10, 0))
        self.assertEqual(sent(first, "call"), ["call"])
        second = World(once, book=Book(path), at=datetime(2026, 12, 14, 10, 5))
        second.clock(minutes=1)
        self.assertEqual(sent(second, "call"), [])
        self.assertEqual(second.engine.snapshot()["subroutines"][0]["stage"], "done")

    def test_editing_a_hand_written_pipelines_trigger_starts_it_afresh_and_removing_it_forgets_it(self):
        path = Path(tempfile.mkdtemp()) / "book.json"
        World(record("workout", DAILY), record("gone", DAILY), book=Book(path))
        self.assertEqual(sorted(Book(path).data["states"]), ["gone", "workout"])
        World(record("workout", {"type": "daily", "at": "21:00"}), book=Book(path))    # edited, and "gone" taken out of the file
        self.assertEqual(Book(path).data["states"], {"workout": {"trigger": {"type": "daily", "at": "21:00"}, "state": {"next": "2026-12-14T21:00"}}})

    def test_hand_written_names_must_differ_and_cannot_look_like_a_texted_one(self):
        for pipelines in ((record("a", DAILY), record("a", DAILY)), (record("#1", DAILY),)):
            with self.assertRaises(ValueError):
                World(*pipelines)


class TestReports(unittest.TestCase):
    """What catseye is told. Never who, never a label, never a text's words."""

    def test_making_running_and_cancelling_are_reported_without_names_or_words(self):
        world = World(BY_TEXT, says=[tool("schedule", repeat="daily", time="08:00", say="Reminder: buy groceries", label="buy groceries"), tool("cancel", id=1)])
        told = []
        world.engine.report = lambda name, data: told.append((name, data))
        world.message("remind me every day at 8 to buy groceries")
        world.clock(datetime(2026, 12, 15, 8, 0))
        world.message("cancel the groceries one")
        self.assertEqual(told, [("subroutine_made", {"when": "daily", "writes": "fixed"}),
                                ("subroutine_ran", {"ok": True, "when": "daily", "writes": "fixed", "late": False}),
                                ("subroutine_cancelled", {"when": "daily"})])
        self.assertNotIn("groceries", json.dumps(told))
        self.assertNotIn('"me"', json.dumps(told))

    def test_with_no_reporter_nothing_is_sent_anywhere(self):
        world = World(record("workout", DAILY))
        world.clock(datetime(2026, 12, 15, 8, 0))             # would raise if report weren't callable
        self.assertEqual(sent(world, "workout"), ["workout"])


class TestStop(unittest.TestCase):
    def test_stop_holds_everything_to_that_person_until_start(self):
        world = World(BY_TEXT, record("nag", DAILY, output={"type": "textbot", "to": "me"}))
        self.assertEqual(world.message("STOP "), [engine.STOPPED])
        self.assertEqual(world.asked, [])                    # no model involved
        world.clock(datetime(2026, 12, 15, 8, 0))
        self.assertEqual(world.texts, [])
        self.assertEqual(world.engine.snapshot()["subroutines"][1]["stage"], "stopped")
        self.assertEqual(world.message("start"), [engine.STARTED])
        world.clock(datetime(2026, 12, 15, 8, 30))
        self.assertEqual(world.texts, [("me", "(Late: this was due Tue 8:00 AM.) nag")])

    def test_stop_also_holds_texts_already_waiting(self):
        world = World(record("nag", DAILY, output={"type": "textbot", "to": "me"}))
        world.statuses = ["down"]                            # notify is down, so the text waits
        world.clock(datetime(2026, 12, 15, 8, 0))
        world.message("stop")
        world.clock(minutes=1)
        self.assertEqual(len(world.texts), 1)                # only the first, failed try
        world.message("start")
        world.clock(minutes=1)
        self.assertEqual(len(world.texts), 2)

    def test_stop_from_someone_the_engine_has_nothing_to_do_with_is_ordinary_chat(self):
        world = World(BY_TEXT)
        self.assertEqual(world.message("stop", sender="stranger"), [])
        self.assertEqual(world.asked, [])                    # not allowed to make subroutines, so no model call either
        # Someone who can make subroutines can stop before having any, and "Stop." counts.
        self.assertEqual(world.message(" Stop. "), [engine.STOPPED])
        self.assertEqual(world.message("START!"), [engine.STARTED])
        self.assertEqual(world.asked, [])


class TestHealth(unittest.TestCase):
    def test_ok_then_clock_behind_then_ok(self):
        now = [1000.0]
        status = Status(uses_clock=True, now=lambda: now[0])
        self.assertEqual(status.report(), "ok")
        now[0] += 121
        self.assertEqual(status.report(), "issues: clock fell behind")
        status.saw(Event("clock", START))
        self.assertEqual(status.report(), "ok")

    def test_a_long_run_is_not_a_stuck_clock_until_it_is_too_long(self):
        now = [1000.0]
        status = Status(uses_clock=True, now=lambda: now[0])
        status.started("#1")
        now[0] += 300                    # the clock's thread is busy running #1
        self.assertEqual(status.report(), "ok")
        now[0] += 301
        self.assertEqual(status.report(), "issues: a run has been going over 10 minutes")
        status.ran("#1", ok=True)
        self.assertEqual(status.report(), "ok")

    def test_failed_pipeline_reported_until_it_succeeds(self):
        world = World(dict(ECHO, process={"type": "template", "text": "{nope}"}))
        world.message("hi", source="cli")
        self.assertEqual(world.engine.health(), "issues: 1 pipeline(s) failed on their last run")
        world.engine.status.ran("echo", ok=True)
        self.assertEqual(world.engine.health(), "ok")

    def test_a_text_stuck_in_the_outbox_is_reported(self):
        world = World(record("nag", DAILY, output={"type": "textbot", "to": "me"}))
        world.statuses = ["down"] * 20
        world.clock(datetime(2026, 12, 15, 8, 0))
        world.clock(minutes=5)
        self.assertEqual(world.engine.health(), "ok")
        world.clock(minutes=6)
        self.assertEqual(world.engine.health(), "issues: 1 text(s) stuck in the outbox")

    def test_texts_only_waiting_their_turn_are_not_stuck(self):
        to_me = {"type": "textbot", "to": "me"}
        world = World(*(record(name, DAILY, output=to_me) for name in "abcd"))
        world.clock(datetime(2026, 12, 15, 8, 0))
        for _ in range(3):                                   # one goes every 5 minutes: the last waits 15
            world.clock(minutes=5)
            self.assertEqual(world.engine.health(), "ok")
        self.assertEqual([text for _, text in world.texts], list("abcd"))


class StopError(Exception):
    pass


class TestInputs(unittest.TestCase):
    def test_clock_emits_each_minute_start(self):
        now = [datetime(2026, 12, 14, 7, 58, 30)]
        events = []

        def emit(event):
            events.append(event)
            if len(events) == 3:
                raise StopError

        def sleep(seconds):
            now[0] += timedelta(seconds=seconds)

        with self.assertRaises(StopError):
            Clock(now=lambda: now[0], sleep=sleep).run(emit)
        self.assertEqual([e.at.strftime("%H:%M:%S") for e in events], ["07:59:00", "08:00:00", "08:01:00"])

    def test_cli_emits_non_empty_lines_from_cli(self):
        events = []
        Cli(lines=["hello\n", "\n", "  there \n"], now=lambda: START).run(events.append)
        self.assertEqual([(e.text, e.sender) for e in events], [("hello", "cli"), ("there", "cli")])

    def test_textbot_answers_with_the_reply_or_none(self):
        textbot = Textbot(now=lambda: START)
        self.assertEqual(textbot.post({"from": "me", "text": "hi"})[0], 503)     # the engine isn't listening yet
        textbot.run(lambda event: event.reply(f"{event.sender} said {event.text}") if "remind" in event.text else None)
        self.assertEqual(textbot.post({"from": " Me ", "text": " remind me "}), (200, {"reply": "me said remind me"}))
        self.assertEqual(textbot.post({"from": "me", "text": "hello"}), (200, {"reply": None}))
        for bad in ({"from": "me"}, {"from": "", "text": "x"}, {"from": "me", "text": " "}, ["me", "x"]):
            self.assertEqual(textbot.post(bad)[0], 400)


if __name__ == "__main__":
    unittest.main()
