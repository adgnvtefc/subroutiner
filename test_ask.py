"""Tests for the model-written process, its tools, and the call to orchestra (a fake gateway, on a spare port)."""
import json
import tempfile
import threading
import unittest
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import engine
import orchestra
import tools
from book import Book
from fakes import BY_TEXT, World, record, says, tool
from inputs import Event

EIGHT = {"type": "daily", "at": "08:00"}
FORECAST = record("weather", EIGHT, {"type": "ask", "prompt": "the weather forecast for New York City"})
MORNING = datetime(2026, 12, 15, 8, 0)


def sent(world):
    return world.engine.fixed[0].record["output"]["sent"]


class TestAsk(unittest.TestCase):
    def test_the_model_writes_the_text(self):
        world = World(FORECAST, says=[says("  Rain today.  ")])
        world.clock(MORNING)
        self.assertEqual(sent(world), ["Rain today."])
        system = world.asked[0][0][0]["content"]
        self.assertIn("the weather forecast for New York City", system)
        self.assertIn("Tuesday 2026-12-15 08:00", system)

    def test_it_can_use_a_tool_and_is_shown_what_the_tool_found(self):
        world = World(FORECAST, says=[tool("weather", place="New York City"), says("Rain, high 62.")])
        world.engine.use_tool = lambda name, arguments: f"{name} for {arguments['place']}: rain, 62"
        world.clock(MORNING)
        self.assertEqual(sent(world), ["Rain, high 62."])
        second = world.asked[1][0]
        self.assertEqual(second[-1], {"role": "tool", "tool_call_id": "call-1", "content": "weather for New York City: rain, 62"})
        self.assertEqual(second[-2]["tool_calls"][0]["function"]["name"], "weather")

    def test_nothing_is_sent_when_the_model_writes_nothing_or_never_stops_using_tools(self):
        for answers in ([says("")], [tool("weather", place="x")] * 4):
            world = World(FORECAST, says=answers)
            world.engine.use_tool = lambda name, arguments: "rain"
            world.clock(MORNING)
            self.assertEqual(sent(world), [])
            self.assertEqual(world.engine.snapshot()["subroutines"][0]["last"]["error"], "ValueError")
            self.assertIn("failed on their last run", world.engine.health())

    def test_a_failed_run_is_tried_again_on_the_next_minutes_then_given_up_for_the_day(self):
        down = OSError("the model server isn't answering")
        world = World(FORECAST, says=[down, says("Rain today.")])
        world.clock(MORNING)
        self.assertEqual(sent(world), [])
        world.clock(minutes=1)
        self.assertEqual(sent(world), ["Rain today."])               # the second try worked
        self.assertEqual(world.engine.health(), "ok")
        world.clock(minutes=1)
        self.assertEqual(len(world.asked), 2)                        # and it isn't run a third time

        world = World(FORECAST, says=[down] * 5)
        for _ in range(5):
            world.clock(MORNING if not world.asked else None, minutes=1 if world.asked else 0)
        self.assertEqual(len(world.asked), 3)                        # three tries, then it waits for tomorrow
        row = world.engine.snapshot()["subroutines"][0]
        self.assertEqual((row["stage"], row["trigger"]["next"]), ("waiting", engine.millis(datetime(2026, 12, 16, 8, 0))))

    def test_a_one_time_run_that_keeps_failing_ends_as_failed_and_stops_being_reported(self):
        once = record("fact", {"type": "once", "at": "2026-12-15T08:00"}, {"type": "ask", "prompt": "a fun fact"})
        world = World(once, says=[OSError("down")] * 3)
        for minute in range(4):
            world.clock(datetime(2026, 12, 15, 8, minute))
        row = world.engine.snapshot()["subroutines"][0]
        self.assertEqual((len(world.asked), row["stage"], row["last"]["ok"]), (3, "done", False))
        self.assertEqual(world.engine.health(), "ok")

    def test_a_one_time_text_that_can_never_be_written_says_so_to_the_person(self):
        world = World(BY_TEXT, says=[tool("schedule", repeat="once", date="2026-12-15", time="08:00", write="a fun fact", label="fun fact")]
                      + [OSError("down")] * 3)
        world.message("at 8 tomorrow text me a fun fact")
        for minute in range(4):
            world.clock(datetime(2026, 12, 15, 8, minute))
        self.assertEqual(world.texts, [("me", 'I couldn\'t write your text "fun fact": something kept going wrong. '
                                              "It was due now and won't be tried again.")])
        self.assertEqual(world.engine.snapshot()["subroutines"][-1]["stage"], "done")

    def test_saving_for_another_reason_mid_run_cannot_lose_a_one_time_text(self):
        # While the model is writing, a STOP from someone else saves the book. If the engine then
        # dies before the model answers, the reminder must still be due when it starts again.
        path = Path(tempfile.mkdtemp()) / "book.json"
        world = World(BY_TEXT, book=Book(path), says=[tool("schedule", repeat="once", date="2026-12-15", time="08:00", write="a fun fact", label="fun fact")])
        world.message("at 8 tomorrow text me a fun fact")

        def dies_mid_call(messages, tools=None, note=None):
            world.engine.book.save()
            raise KeyboardInterrupt        # the engine is killed here
        world.engine.chat = dies_mid_call
        with self.assertRaises(KeyboardInterrupt):
            world.engine.tick(world.engine.texted[1], Event("clock", datetime(2026, 12, 15, 8, 0)))
        again = World(BY_TEXT, book=Book(path), says=[says("Octopuses have three hearts.")], at=datetime(2026, 12, 15, 8, 3))
        again.clock()
        self.assertEqual(again.texts, [("me", "Octopuses have three hearts.")])
        again.clock(minutes=6)
        self.assertEqual(len(again.texts), 1)


FOUND = {"results": [{"name": "New York", "admin1": "New York", "country": "United States", "latitude": 40.7, "longitude": -74.0}]}
DAILY = {"daily": {"time": ["2026-12-14", "2026-12-15"], "weather_code": [63, 0], "temperature_2m_max": [62.4, 64.4],
                   "temperature_2m_min": [45.8, 51.9], "precipitation_probability_max": [94, 5], "wind_speed_10m_max": [23.1, 15.2]}}


class TestTools(unittest.TestCase):
    def test_weather_looks_up_the_place_then_its_forecast(self):
        asked = []

        def fetch(url, params):
            asked.append((url, params))
            return FOUND if url == tools.GEOCODE else DAILY

        with mock.patch.object(tools, "fetch", fetch):
            text = tools.run("weather", {"place": "New York City"})
        self.assertEqual(text.splitlines(), [
            "New York, New York, United States",
            "Monday Dec 14: rain, high 62°F, low 46°F, 94% chance of rain or snow, wind up to 23 mph",
            "Tuesday Dec 15: clear, high 64°F, low 52°F, 5% chance of rain or snow, wind up to 15 mph"])
        self.assertEqual(asked[0][1]["name"], "New York City")
        self.assertEqual((asked[1][1]["latitude"], asked[1][1]["longitude"]), (40.7, -74.0))

    def test_a_failure_comes_back_as_words(self):
        with mock.patch.object(tools, "fetch", lambda url, params: {}):
            self.assertEqual(tools.run("weather", {"place": "Nowhereville"}), "no place called 'Nowhereville' was found")
        with mock.patch.object(tools, "fetch", mock.Mock(side_effect=OSError("offline"))):
            self.assertEqual(tools.run("weather", {"place": "Paris"}), "error: the weather tool failed (OSError)")
        self.assertEqual(tools.run("launch", {}), "error: the launch tool failed (KeyError)")
        self.assertEqual(tools.run("weather", {"city": "Paris"}), "error: the weather tool failed (TypeError)")

    def test_the_model_is_told_about_every_tool(self):
        self.assertEqual([s["function"]["name"] for s in tools.schemas()], list(tools.TOOLS))


class FakeGateway(BaseHTTPRequestHandler):
    seen, answer = [], {}

    def do_POST(self):
        FakeGateway.seen.append((self.path, self.headers["Authorization"], json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        body = json.dumps(FakeGateway.answer).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class TestOrchestra(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGateway)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        FakeGateway.seen = []
        patches = (mock.patch.object(orchestra, "GATEWAY", f"http://127.0.0.1:{self.server.server_address[1]}/subroutiner/v1"),
                   mock.patch.dict("os.environ", {"OMLX_API_KEY": "test-key"}))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def test_a_call_goes_to_the_gateway_with_the_key_the_tools_and_a_note(self):
        FakeGateway.answer = {"choices": [{"finish_reason": "stop", "message": {"content": "hello"}}]}
        message = orchestra.chat([{"role": "user", "content": "hi"}], tools=[{"type": "function"}], note={"for": "ask"})
        self.assertEqual(message, {"content": "hello"})
        path, key, body = FakeGateway.seen[0]
        self.assertEqual((path, key), ("/subroutiner/v1/chat/completions", "Bearer test-key"))
        self.assertEqual(body, {"model": orchestra.MODEL, "messages": [{"role": "user", "content": "hi"}],
                                "tools": [{"type": "function"}], "metadata": {"for": "ask"}})

    def test_a_cut_off_reply_is_never_used(self):
        FakeGateway.answer = {"choices": [{"finish_reason": "length", "message": {"content": "Let me think about wh"}}]}
        with self.assertRaisesRegex(ValueError, "cut off"):
            orchestra.chat([{"role": "user", "content": "hi"}])

    def test_calls_reads_the_tools_a_message_asks_for(self):
        self.assertEqual(orchestra.calls(tool("weather", place="Paris")), [("call-1", "weather", {"place": "Paris"})])
        self.assertEqual(orchestra.calls({"content": "no"}), [])
        self.assertEqual(orchestra.calls({"tool_calls": [{"function": {"name": "show", "arguments": ""}}]}), [("", "show", {})])


if __name__ == "__main__":
    unittest.main()
