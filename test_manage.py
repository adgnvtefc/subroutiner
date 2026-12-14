"""Tests for making, listing and cancelling subroutines by text. The model is scripted:
these check what the engine does with the model's answer, and that it trusts none of it unchecked.
"""
import unittest
from datetime import datetime

from fakes import BY_TEXT, World, record, says, tool

BY_CLI = record("by-cli", {"type": "message", "source": "cli"}, {"type": "manage"}, {"type": "reply"})
GROCERIES = dict(repeat="once", date="2026-12-15", time="22:00", say="Reminder: buy groceries", label="buy groceries")
WEATHER = dict(repeat="daily", time="08:00", write="the weather forecast for New York City", label="NYC weather")


def texted(world):
    return [p.record for p in world.engine.texted.values()]


class TestMaking(unittest.TestCase):
    def test_a_reminder_becomes_a_one_time_fixed_text_to_the_person_who_asked(self):
        world = World(BY_TEXT, says=[tool("schedule", **GROCERIES)])
        reply = world.message("remind me at 10 pm tomorrow to buy groceries")
        self.assertEqual(reply, ['Set #1: "buy groceries", on Tue Dec 15 at 10:00 PM. To remove it, text: cancel #1'])
        sub = texted(world)[0]
        self.assertEqual((sub["owner"], sub["trigger"], sub["process"], sub["output"]),
                         ("me", {"type": "once", "at": "2026-12-15T22:00"},
                          {"type": "template", "text": "Reminder: buy groceries"}, {"type": "textbot", "to": "me"}))
        world.clock(datetime(2026, 12, 15, 22, 0))
        self.assertEqual(world.texts, [("me", "Reminder: buy groceries")])

    def test_a_forecast_becomes_a_daily_text_the_model_writes_each_time(self):
        world = World(BY_TEXT, says=[tool("schedule", **WEATHER), says("Rain today, high 62.")])
        reply = world.message("text me every morning at 8 am the weather forecast for new york city")
        self.assertEqual(reply, ['Set #1: "NYC weather", every day at 8:00 AM. To remove it, text: cancel #1'])
        self.assertEqual(texted(world)[0]["process"], {"type": "ask", "prompt": "the weather forecast for New York City"})
        world.clock(datetime(2026, 12, 15, 8, 0))
        self.assertEqual(world.texts, [("me", "Rain today, high 62.")])

    def test_the_model_is_told_the_time_the_coming_days_and_what_they_have(self):
        world = World(BY_TEXT, says=[tool("schedule", **WEATHER), says("no")])
        world.message("weather every morning please")
        world.message("thanks!")
        system = world.asked[1][0][0]["content"]
        self.assertIn("Now: Monday 2026-12-14 09:30.", system)
        self.assertIn("Tue 2026-12-15", system)
        self.assertIn("#1 NYC weather: every day at 8:00 AM", system)
        self.assertEqual([t["function"]["name"] for t in world.asked[1][1]], ["schedule", "cancel", "show"])

    def test_a_text_that_is_not_about_subroutines_gets_no_reply(self):
        world = World(BY_TEXT, says=[says("no")])
        self.assertEqual(world.message("how tall is mount everest?"), [])
        self.assertEqual(texted(world), [])

    def test_only_the_people_named_in_the_trigger_can_make_one(self):
        world = World(BY_TEXT)
        self.assertEqual(world.message("remind me at 9 to stretch", sender="friend"), [])
        self.assertEqual(world.asked, [])                    # their text never reached the model

    def test_weekly_and_a_time_with_no_date(self):
        world = World(BY_TEXT, says=[tool("schedule", repeat="weekly", days=["fri", "mon", "someday"], time="07:15", say="Gym", label="gym"),
                                     tool("schedule", repeat="once", time="22:00", say="Late", label="late"),
                                     tool("schedule", repeat="once", time="09:00", say="Early", label="early")])
        self.assertIn("every Mon, Fri at 7:15 AM", world.message("gym on mondays and fridays at 7:15")[0])
        self.assertIn("on Mon Dec 14 at 10:00 PM", world.message("at 10 pm remind me: late")[0])     # still to come today
        self.assertIn("on Tue Dec 15 at 9:00 AM", world.message("at 9 am remind me: early")[0])      # already past today

    def test_what_the_model_asks_for_is_checked_before_anything_is_made(self):
        bad = [(dict(GROCERIES, time="10pm"), "I need a time"),
               (dict(GROCERIES, date="tomorrow"), "which day"),
               (dict(GROCERIES, date="2026-12-13"), "already passed"),
               (dict(GROCERIES, repeat="hourly"), "when you want it"),
               (dict(WEATHER, repeat="weekly"), "which days"),
               (dict(repeat="daily", time="08:00", label="nothing"), "what to send")]
        world = World(BY_TEXT, says=[tool("schedule", **arguments) for arguments, _ in bad])
        for _, reason in bad:
            reply = world.message("something odd")[0]
            self.assertTrue(reply.startswith("I couldn't set that up: ") and reason in reply, reply)
        self.assertEqual(texted(world), [])

    def test_braces_in_a_reminder_are_sent_as_they_are(self):
        world = World(BY_TEXT, says=[tool("schedule", **dict(GROCERIES, say="buy {eggs} and {text}"))])
        world.message("remind me")
        world.clock(datetime(2026, 12, 15, 22, 0))
        self.assertEqual(world.texts, [("me", "buy {eggs} and {text}")])

    def test_at_most_twenty_each(self):
        world = World(BY_TEXT, says=[tool("schedule", **WEATHER)] * 21)
        replies = [world.message("again")[0] for _ in range(21)]
        self.assertIn("Set #20", replies[19])
        self.assertEqual(replies[20], "I couldn't set that up: you already have 20. Cancel one first.")

    def test_made_from_the_command_line_it_prints(self):
        world = World(BY_CLI, says=[tool("schedule", **GROCERIES)])
        world.message("remind me", sender="cli", source="cli")
        self.assertEqual(texted(world)[0]["output"], {"type": "print"})


class TestListingAndCancelling(unittest.TestCase):
    def setUp(self):
        self.world = World(BY_TEXT, says=[tool("schedule", **GROCERIES), tool("schedule", **WEATHER)])
        self.world.message("one")
        self.world.message("two")

    def test_show(self):
        self.world.says = [tool("show")]
        self.assertEqual(self.world.message("what do i have?"),
                         ["Your subroutines:\n#1 buy groceries: on Tue Dec 15 at 10:00 PM\n#2 NYC weather: every day at 8:00 AM"])

    def test_cancel_removes_it_for_good(self):
        self.world.says = [tool("cancel", id=2), tool("show")]
        self.assertEqual(self.world.message("stop the weather texts"), ['Cancelled #2: "NYC weather".'])
        self.assertEqual(self.world.message("list"), ["Your subroutines:\n#1 buy groceries: on Tue Dec 15 at 10:00 PM"])
        self.world.clock(datetime(2026, 12, 15, 8, 0))
        self.assertEqual(self.world.texts, [])

    def test_cancelling_one_that_is_not_theirs_changes_nothing(self):
        self.world.says = [tool("cancel", id=7)]
        self.assertTrue(self.world.message("cancel 7")[0].startswith("You have no #7. Your subroutines:"))
        other = World(BY_TEXT, book=self.world.engine.book, says=[tool("cancel", id=1)])
        other.engine.fixed[0].trigger["from"] = ["friend"]
        self.assertTrue(other.message("cancel #1", sender="friend")[0].startswith("You have no #1."))
        self.assertEqual(len(self.world.engine.book.mine("me")), 2)

    def test_a_finished_one_is_no_longer_listed(self):
        self.world.clock(datetime(2026, 12, 15, 22, 0))
        self.world.says = [tool("show")]
        self.assertEqual(self.world.message("list"), ["Your subroutines:\n#2 NYC weather: every day at 8:00 AM"])

    def test_several_tool_calls_in_one_answer_are_all_done(self):
        both = tool("cancel", id=1)
        both["tool_calls"].append(tool("cancel", id=2)["tool_calls"][0])
        self.world.says = [both, tool("show")]
        self.assertEqual(self.world.message("cancel everything"), ['Cancelled #1: "buy groceries".\nCancelled #2: "NYC weather".'])
        self.assertEqual(self.world.message("list"), ["You have no subroutines."])


if __name__ == "__main__":
    unittest.main()
