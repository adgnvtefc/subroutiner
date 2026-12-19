"""The engine with a fake clock, orchestra and textbot: what a reminder is, the agent's tools,
the every-minute sender, and where an incoming text goes."""
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import incoming
import reminder
from book import Book
from engine import Engine
from fakes import START, World, daily, once


class TestReminder(unittest.TestCase):
    def test_entries_are_checked_and_tidied(self):
        clean = reminder.check([{"text": "  buy   groceries ", "time": "22:00", "date": "2026-12-15"},
                                {"text": "gym", "time": "7:00", "days": ["fri", "mon"]}], START)
        self.assertEqual(clean, [{"text": "buy groceries", "time": "22:00", "date": "2026-12-15"},
                                 {"text": "gym", "time": "07:00", "days": ["mon", "fri"]}])

    def test_what_is_wrong_is_said_in_words(self):
        for entries, expected in (([dict(daily(), time="25:00")], "24-hour"), ([dict(daily(), date="2026-12-20")], "not both"),
                                  ([{"text": "x", "time": "09:00"}], "not both"), ([once(date="2026-12-01")], "already passed"),
                                  ([once(date="tomorrow")], "YYYY-MM-DD"), ([daily(days=["funday"])], "names from"),
                                  ([daily(text=" ")], "1 to 300"), ([daily()] * 11, "1 to 10"), ([], "1 to 10"), ("gym at 7", "1 to 10"),
                                  (["gym"], "object")):
            with self.assertRaises(ValueError, msg=entries) as wrong:
                reminder.check(entries, START)
            self.assertIn(expected, str(wrong.exception))

    def test_when_an_entry_is_due_and_when_it_comes_next(self):
        monday_nine = START
        self.assertEqual(reminder.times(daily(time="08:00"), monday_nine), (datetime(2026, 12, 14, 8), datetime(2026, 12, 15, 8)))
        self.assertEqual(reminder.times(daily(time="09:00", days=["wed"]), monday_nine), (datetime(2026, 12, 9, 9), datetime(2026, 12, 16, 9)))
        self.assertEqual(reminder.times(once(), monday_nine), (None, datetime(2026, 12, 17, 15, 30)))
        self.assertEqual(reminder.times(once(), datetime(2026, 12, 18)), (datetime(2026, 12, 17, 15, 30), None))

    def test_an_entry_in_words(self):
        self.assertEqual(reminder.describe(daily()), '"stretch" every day at 9:05 AM')
        self.assertEqual(reminder.describe(daily(days=["mon", "tue", "wed", "thu", "fri"], time="19:30")), '"stretch" every weekday at 7:30 PM')
        self.assertEqual(reminder.describe(daily(days=["mon", "wed", "fri"])), '"stretch" every Mon, Wed and Fri at 9:05 AM')
        self.assertEqual(reminder.describe(daily(days=["sun"], time="00:15")), '"stretch" every Sun at 12:15 AM')
        self.assertEqual(reminder.describe(once()), '"call the dentist" on Thu Dec 17 at 3:30 PM')


class TestTools(unittest.TestCase):
    def setUp(self):
        self.world = World()
        self.tool = self.world.engine.tool

    def test_a_draft_sends_nothing_until_the_person_has_seen_it_and_said_yes(self):
        self.assertIn("Drafted", self.tool("s1", "ana", "set_reminder", {"entries": [daily()]}))
        mine = self.world.engine.book.by_session("s1")
        self.assertEqual((mine["id"], mine["owner"], mine["entries"], self.world.engine.state(mine)), (1, "ana", [], "not set yet"))
        self.assertIn("hasn't seen", self.tool("s1", "ana", "confirm_reminder", {}))     # yes can't come in the same turn as the draft
        self.world.minutes(10)
        self.assertEqual(self.world.sent, [])
        self.world.engine.show(mine)
        self.assertEqual(self.tool("s1", "ana", "confirm_reminder", {}), "Set.")
        self.assertEqual((mine["draft"], self.world.engine.state(mine)), (None, "set"))
        self.assertEqual(self.world.orchestra.notes, [("s1", "This session is reminder #1 for ana.")])   # the session knows its reminder

    def test_a_change_keeps_the_old_times_running_until_yes(self):
        mine = self.world.set("ana", [daily(time="09:05")])
        self.tool(mine["session"], "ana", "set_reminder", {"entries": [daily(time="09:20")]})
        self.world.minutes(6)
        self.assertEqual(self.world.sent, [("ana", "stretch", 1)])      # 9:05 still went
        self.world.engine.show(mine)
        self.tool(mine["session"], "ana", "confirm_reminder", {})
        self.world.minutes(20)
        self.assertEqual(len(self.world.sent), 2)                       # and now 9:20 does
        self.assertEqual(len(self.world.engine.book.data["reminders"]), 1)     # the same reminder, in the same session

    def test_cancel_and_what_cant_be_done(self):
        self.assertIn("no reminder to cancel", self.tool("s1", "ana", "cancel_reminder", {}))
        self.assertIn("no draft", self.tool("s1", "ana", "confirm_reminder", {}))
        self.assertIn("no tool", self.tool("s1", "ana", "delete_everything", {}))
        self.assertIn("24-hour", self.tool("s1", "ana", "set_reminder", {"entries": [daily(time="25:00")]}))
        self.assertIsNone(self.world.engine.did("s1"))                  # none of those counts as something the agent did
        mine = self.world.set("ana", [daily()])
        self.assertEqual(self.tool(mine["session"], "ana", "cancel_reminder", {}), "Cancelled.")
        self.world.minutes(10)
        self.assertEqual((self.world.sent, self.world.engine.state(mine)), ([], "cancelled"))


class TestEveryMinute(unittest.TestCase):
    def setUp(self):
        self.world = World()

    def test_each_entry_is_sent_at_its_minute_once(self):
        mine = self.world.set("ana", [daily("stretch", "09:05"), daily("water", "09:07", ["mon"]), once("dentist", "09:08", "2026-12-14")])
        self.world.minutes(4)
        self.assertEqual(self.world.sent, [])
        self.world.minutes(10)
        self.assertEqual([text for _, text, _ in self.world.sent], ["stretch", "water", "dentist"])
        self.assertEqual(mine["sent"][0], {"at": "2026-12-14T09:05", "text": "stretch", "result": "sent"})
        self.assertEqual(self.world.orchestra.notes[0], (mine["session"], 'Sent Mon Dec 14 at 9:05 AM: "stretch"'))   # its session is told
        self.world.minutes(24 * 60)
        self.assertEqual([text for _, text, _ in self.world.sent][3:], ["stretch"])     # only the daily one comes round again

    def test_a_reminder_for_one_date_is_finished_afterwards(self):
        mine = self.world.set("ana", [once("dentist", "09:02", "2026-12-14")])
        self.assertEqual((self.world.engine.state(mine), self.world.engine.next(mine)), ("set", datetime(2026, 12, 14, 9, 2)))
        self.world.minutes(3)
        self.assertEqual((self.world.engine.state(mine), len(self.world.sent)), ("finished", 1))

    def test_a_text_that_certainly_didnt_go_is_tried_again_and_one_that_may_have_never_is(self):
        self.world.set("ana", [daily(time="09:01")])
        self.world.results = ["later", "later", "unsure"]
        self.world.minutes(5)
        self.assertEqual(len(self.world.sent), 3)      # two tries that certainly failed, then one that may have gone: no fourth
        self.assertIn("unsure", self.world.engine.health())

    def test_a_text_over_an_hour_late_isnt_sent(self):
        mine = self.world.set("ana", [daily(time="09:01")])
        self.world.at += timedelta(hours=3)            # the Mac was asleep
        self.world.engine.tick()
        self.assertEqual((self.world.sent, mine["sent"][-1]["result"]), ([], "missed"))

    def test_stop_holds_everything_for_that_person(self):
        self.world.set("ana", [daily(time="09:01")])
        self.world.set("ben", [daily(time="09:01")])
        self.world.engine.stop("ana", True)
        self.world.minutes(3)
        self.assertEqual([to for to, _, _ in self.world.sent], ["ben"])
        self.world.engine.stop("ana", False)
        self.world.minutes(1)
        self.assertEqual([to for to, _, _ in self.world.sent], ["ben", "ana"])     # still within the hour, so it goes now

    def test_a_restart_in_the_middle_of_a_send_never_sends_it_again(self):
        path = Path(tempfile.mkdtemp()) / "book.json"
        world = World(path)
        world.set("ana", [daily(time="09:01")])

        def dies(to, text, note):
            raise KeyboardInterrupt     # the engine is stopped while the text is on its way out
        world.engine.send = dies
        world.at += timedelta(minutes=1)
        with self.assertRaises(KeyboardInterrupt):
            world.engine.tick()
        again = World(path)
        again.at = world.at
        again.minutes(5)
        self.assertEqual(again.sent, [])
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)     # and the book is this account's alone

    def test_without_textbot_nothing_is_sent_and_health_says_so(self):
        world = World(linked=False)
        mine = world.set("ana", [daily(time="09:01")])
        world.minutes(2)
        self.assertEqual(mine["sent"][-1]["result"], "not linked to textbot")
        self.assertIn("not linked to textbot", world.engine.health())
        self.assertEqual(Engine(Book(), send=lambda *a: "sent").health(), "ok")


class TestMadeOnThePage(unittest.TestCase):
    def setUp(self):
        self.world = World()
        self.orchestra = self.world.orchestra

    def make(self, entries, person="ana"):
        return self.world.engine.create({"name": person}, {"entries": entries})

    def test_it_is_set_at_once_and_sends_with_no_session(self):
        status, made = self.make([daily("stretch", "09:03", ["mon"])])
        self.assertEqual((status, made), (200, {"id": 1, "words": '#1: "stretch" every Mon at 9:03 AM'}))
        mine = self.world.engine.book.of("ana")[0]
        self.assertEqual((mine["session"], self.world.engine.state(mine)), (None, "set"))
        self.world.minutes(5)
        self.assertEqual(self.world.sent, [("ana", "stretch", 1)])
        self.assertEqual(self.orchestra.notes, [])                      # no session to write to, and no failure for it
        self.assertEqual(self.world.engine.health(), "ok")

    def test_it_never_sends_for_a_time_before_it_was_made(self):
        self.make([daily("too late", "08:00")])
        self.world.minutes(5)
        self.assertEqual(self.world.sent, [])

    def test_bad_entries_are_refused_and_nothing_is_kept(self):
        for entries in ([], [daily(text="")], [daily(days=[])], [once(date="2026-12-13")], None):
            status, answer = self.make(entries)
            self.assertEqual(status, 400, entries)
            self.assertIn("error", answer)
        self.assertEqual(self.world.engine.book.of("ana"), [])

    def test_a_text_about_it_later_becomes_its_session(self):
        self.make([daily("stretch", "07:00")])
        self.orchestra.sorts = ["change 1"]
        self.orchestra.script = [[("set_reminder", {"entries": [daily("stretch", "08:00")]})], [("confirm_reminder", {})]]
        proposed = incoming.handle(self.world.engine, "ana", "make the stretch one 8 am", [])
        self.assertIn("made on a web page. It is now set as #1:", self.orchestra.turns[0][2])     # the agent is told which reminder
        self.assertEqual(proposed["note"], {"category": "proposed", "reminder": 1, "session": "session-1"})
        incoming.handle(self.world.engine, "ana", "yes", [proposed["note"]])
        reminders = self.world.engine.book.of("ana")
        self.assertEqual(len(reminders), 1)                               # changed, not a second one
        self.assertEqual((reminders[0]["session"], reminders[0]["entries"][0]["time"]), ("session-1", "08:00"))
        self.assertEqual(self.world.engine.adopting, {})

    def test_its_session_is_kept_even_if_the_agent_only_asks(self):
        self.make([daily("stretch", "07:00")])
        self.orchestra.sorts = ["change 1"]
        self.orchestra.script = ["To what time?"]
        asked = incoming.handle(self.world.engine, "ana", "move the stretch one", [])
        self.assertEqual((asked["note"]["reminder"], self.world.engine.book.of("ana")[0]["session"]), (1, "session-1"))
        self.assertEqual(self.world.engine.adopting, {})


class TestIncoming(unittest.TestCase):
    def setUp(self):
        self.world = World()
        self.orchestra = self.world.orchestra

    def text(self, words, recent=(), person="ana"):
        return incoming.handle(self.world.engine, person, words, list(recent))

    def test_a_new_reminder_is_drafted_shown_then_set_on_yes(self):
        self.orchestra.sorts = ["new"]
        self.orchestra.script = [[("set_reminder", {"entries": [once("buy groceries", "22:00", "2026-12-15")]})], [("confirm_reminder", {})]]
        first = self.text("remind me at 10 pm tomorrow to buy groceries")
        self.assertEqual(first["reply"], 'Not set yet. #1: "buy groceries" on Tue Dec 15 at 10:00 PM\nReply yes to set it, or tell me what to change.')
        self.assertEqual(first["note"], {"category": "proposed", "reminder": 1, "session": "session-1"})
        self.assertEqual(self.orchestra.turns[0][2], "[It is Monday 2026-12-14 09:00] remind me at 10 pm tomorrow to buy groceries")
        second = self.text("yes", [first["note"]])
        self.assertEqual(second["reply"], 'Set. #1: "buy groceries" on Tue Dec 15 at 10:00 PM\nTo change or cancel it, just text me.')
        self.assertEqual(second["note"]["category"], "confirmed")
        self.assertEqual(len(self.orchestra.asked), 1)                       # "yes" went straight to the session: nothing sorted it
        self.assertEqual([turn[1] for turn in self.orchestra.turns], ["session-1", "session-1"])
        self.assertEqual(self.orchestra.notes[-1], ("session-1", 'Reminder #1 is now set. #1: "buy groceries" on Tue Dec 15 at 10:00 PM'))

    def test_several_texts_in_one_reminder_are_listed_line_by_line(self):
        self.orchestra.sorts = ["new"]
        self.orchestra.script = [[("set_reminder", {"entries": [daily("stretch", "07:00", ["mon", "tue", "wed", "thu", "fri"]), daily("call home", "18:00", ["sun"])]})]]
        self.assertEqual(self.text("...")["reply"], 'Not set yet. #1:\n- "stretch" every weekday at 7:00 AM\n- "call home" every Sun at 6:00 PM\n'
                                                    "Reply yes to set it, or tell me what to change.")

    def test_a_change_goes_to_that_reminders_own_session(self):
        self.world.set("ana", [daily("gym")], session="gym-session")
        self.world.set("ana", [daily("water")], session="water-session")
        self.orchestra.sorts = ["change 2", "Change #1"]
        self.orchestra.script = [[("cancel_reminder", {})], "To what time?"]
        gone = self.text("stop the water one")
        self.assertEqual((gone["reply"], gone["note"]), ("Cancelled #2. Nothing more will be sent from it.",
                                                         {"category": "cancelled", "reminder": 2, "session": "water-session"}))
        self.assertIn('#1: "gym" every day at 9:05 AM', self.orchestra.asked[0][1]["content"])     # the sorter saw their list
        asked = self.text("move gym", [{"category": "delivered", "reminder": 1, "session": "gym-session"}])
        self.assertEqual((asked["reply"], asked["note"]["category"], self.orchestra.turns[-1][1]), ("To what time?", "asked", "gym-session"))
        self.assertIn("about reminder #1", self.orchestra.asked[1][1]["content"])                  # and what was last sent

    def test_listing_needs_no_agent(self):
        self.orchestra.sorts = ["list", "list"]
        self.assertEqual(self.text("what do i have?")["reply"], "You have no reminders. To set one, text me what to send you and when.")
        self.world.set("ana", [daily("gym")])
        self.world.set("ben", [daily("not yours")])
        self.assertEqual(self.text("what do i have?"), {"reply": 'Your reminders:\n#1: "gym" every day at 9:05 AM\nTo change or cancel one, text me what to change.',
                                                        "note": {"category": "listed"}})

    def test_everything_else_passes_to_the_chatbot(self):
        self.world.set("ben", [daily("bens")])
        self.orchestra.sorts = ["none", "I think this is about lunch.", "change 1", RuntimeError("down"), "new", "new", "new"]
        self.orchestra.script = [OSError("orchestra is down"), "cut_off", [("not_about_reminders", {})]]
        for words in ("hello!", "lunch?", "cancel bens reminder", "hi", "remind me", "remind me", "remind me"):
            self.assertEqual(self.text(words), incoming.PASS, words)
        self.assertIn("sorting a text", self.world.engine.health())
        self.assertIn("a turn with the agent", self.world.engine.health())
        self.assertEqual(self.world.engine.book.of("ana"), [])

    def test_the_way_out_of_a_session(self):
        self.orchestra.sorts = ["new", "none"]
        self.orchestra.script = ["What time?", [("not_about_reminders", {})]]
        asked = self.text("remind me to stretch")
        self.assertEqual((asked["reply"], asked["note"]), ("What time?", {"category": "asked", "reminder": None, "session": "session-1"}))
        self.assertEqual(self.text("actually what's for lunch", [asked["note"]]), incoming.PASS)     # the agent hands it back
        self.assertEqual(self.text("ok", [asked["note"], incoming.PASS["note"]]), incoming.PASS)       # and the session isn't waiting any more

    def test_a_text_about_another_reminder_leaves_the_waiting_session_and_is_sorted(self):
        water = self.world.set("ana", [daily("water")], session="water-session")
        self.orchestra.sorts = ["new", "new"]
        self.orchestra.script = ["Reminders can't send the weather yet.", "For which days?", [("not_about_reminders", {})], [("cancel_reminder", {})]]
        told = self.text("text me the weather every morning")
        self.assertEqual(told["note"]["category"], "said")              # a statement isn't waiting for an answer
        asked = self.text("remind me to stretch at 7", [told["note"]])
        self.assertEqual(asked["note"]["category"], "asked")            # a question is
        self.orchestra.sorts = ["change 1"]
        gone = self.text("cancel #1", [told["note"], asked["note"]])
        self.assertEqual((gone["reply"], self.world.engine.state(water)), ("Cancelled #1. Nothing more will be sent from it.", "cancelled"))
        self.assertEqual([turn[1] for turn in self.orchestra.turns][-2:], [asked["note"]["session"], "water-session"])   # tried there, then sent on

    def test_stop_and_start_use_no_model(self):
        self.assertEqual(self.text(" stop ")["note"], {"category": "stopped"})
        self.assertEqual(self.world.engine.book.data["stopped"], ["ana"])
        self.assertIn("Started again", self.text("START")["reply"])
        self.assertEqual((self.world.engine.book.data["stopped"], self.orchestra.asked, self.orchestra.turns), ([], [], []))


if __name__ == "__main__":
    unittest.main()
