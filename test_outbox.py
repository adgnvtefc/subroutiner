"""Tests for sending: the outbox, and the call to textbot notify (a fake one, on a spare port)."""
import json
import tempfile
import threading
import unittest
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import outputs
from book import Book
from fakes import World, record

EIGHT = {"type": "daily", "at": "08:00"}
TO_ME = {"type": "textbot", "to": "me"}
MORNING = datetime(2026, 12, 15, 8, 0)


class TestOutbox(unittest.TestCase):
    def test_a_text_goes_out_on_the_minute_it_is_made(self):
        world = World(record("nag", EIGHT, output=TO_ME))
        world.clock(MORNING)
        self.assertEqual(world.texts, [("me", "nag")])
        snap = world.engine.snapshot()
        self.assertEqual(snap["outbox"], [])
        self.assertEqual([(r["to"], r["from"], r["result"]) for r in snap["recent"]], [("me", "nag", "sent")])

    def test_two_texts_to_one_person_are_spaced_five_minutes_apart_and_neither_is_lost(self):
        world = World(record("a", EIGHT, output=TO_ME), record("b", EIGHT, output=TO_ME), record("c", EIGHT, output={"type": "textbot", "to": "you"}))
        world.clock(MORNING)
        self.assertEqual(world.texts, [("me", "a"), ("you", "c")])       # one each; b waits
        self.assertEqual(world.engine.snapshot()["subroutines"][1]["stage"], "sending")
        world.clock(minutes=4)
        self.assertEqual(len(world.texts), 2)                            # not even tried: notify would refuse it
        world.clock(minutes=1)
        self.assertEqual(world.texts[2], ("me", "b"))

    def test_a_text_that_certainly_was_not_sent_stays_and_is_tried_again(self):
        for answer in (429, "down"):      # this person was texted too recently; notify isn't running
            world = World(record("nag", EIGHT, output=TO_ME))
            world.statuses = [answer]
            world.clock(MORNING)
            self.assertEqual([i["state"] for i in world.engine.snapshot()["outbox"]], ["queued"], answer)
            world.clock(minutes=1)
            self.assertEqual(world.texts, [("me", "nag")] * 2, answer)
            self.assertEqual(world.engine.snapshot()["outbox"], [])

    def test_a_text_that_may_have_gone_out_is_never_sent_again(self):
        # Messages failed or timed out (502), no answer in time (None), or the send blew up: any of
        # these can happen after the text has left, so it's noted and dropped, not tried again.
        for answer in (502, None, OSError("odd")):
            world = World(record("nag", EIGHT, output=TO_ME))
            world.statuses = [answer]
            world.clock(MORNING)
            world.clock(minutes=1)
            world.clock(minutes=5)
            self.assertEqual(world.texts, [("me", "nag")], answer)
            snap = world.engine.snapshot()
            self.assertEqual((snap["outbox"], snap["recent"][0]["result"]), ([], "unknown"), answer)
            self.assertEqual(world.engine.health(), "issues: the last text may not have gone out")

    def test_while_textbot_refuses_the_token_everything_waits_and_health_says_so(self):
        world = World(record("nag", EIGHT, output=TO_ME))
        world.statuses = [401, 401]
        world.clock(MORNING)
        world.clock(minutes=1)
        self.assertEqual([i["state"] for i in world.engine.snapshot()["outbox"]], ["queued"])
        self.assertEqual(world.engine.health(), "issues: textbot refuses the engine's token")
        world.clock(minutes=1)                               # the token is fixed
        self.assertEqual((world.engine.snapshot()["outbox"], world.engine.health()), ([], "ok"))

    def test_a_text_being_sent_is_not_picked_up_a_second_time(self):
        world = World(record("nag", EIGHT, output=TO_ME))
        book = world.engine.book
        book.queue("me", "first", "nag", "2026-12-15T08:00")
        book.queue("me", "second", "nag", "2026-12-15T08:00")
        book.mark(book.outbox[0], "sending")                 # as if another send were in the middle of it
        self.assertEqual(book.ready(MORNING), [])            # and the second doesn't jump the first

    def test_a_text_notify_refuses_for_good_is_dropped_and_noted(self):
        world = World(record("nag", EIGHT, output=TO_ME))
        world.statuses = [404]
        world.clock(MORNING)
        world.clock(minutes=1)
        self.assertEqual(len(world.texts), 1)
        self.assertEqual(world.engine.snapshot()["recent"][0]["result"], "unknown contact")
        self.assertEqual(world.engine.health(), "issues: the last text wasn't sent: unknown contact")

    def test_stopping_mid_send_never_sends_twice(self):
        path = Path(tempfile.mkdtemp()) / "book.json"
        world = World(record("nag", EIGHT, output=TO_ME), book=Book(path))

        def dies(to, text):
            raise KeyboardInterrupt      # the engine is killed while notify is sending

        world.engine.post = dies
        with self.assertRaises(KeyboardInterrupt):
            world.clock(MORNING)
        self.assertEqual(json.loads(path.read_text())["outbox"][0]["state"], "sending")
        again = World(record("nag", EIGHT, output=TO_ME), book=Book(path), at=datetime(2026, 12, 15, 8, 0, 40))
        again.clock(datetime(2026, 12, 15, 8, 1))
        self.assertEqual(again.texts, [])
        self.assertEqual(again.engine.snapshot()["recent"][0]["result"], "unknown")

    def test_a_long_text_is_cut_to_what_notify_takes(self):
        world = World(record("long", EIGHT, {"type": "template", "text": "word " * 100}, TO_ME))
        world.clock(MORNING)
        self.assertEqual(len(world.texts[0][1]), outputs.MAX_TEXT)
        self.assertTrue(world.texts[0][1].endswith("…"))

    def test_only_the_last_thirty_sends_are_remembered_and_never_their_words(self):
        book = Book()
        for i in range(40):
            book.queue("me", f"secret {i}", "nag", "2026-12-15T08:00")
            book.finish(book.outbox[0], "sent", "2026-12-15T08:00")
        self.assertEqual(len(book.recent), 30)
        self.assertNotIn("secret", json.dumps(book.recent))


class FakeNotify(BaseHTTPRequestHandler):
    seen, answers = [], []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeNotify.seen.append((self.headers["Authorization"], body))
        self.send_response(FakeNotify.answers.pop(0))
        self.end_headers()

    def log_message(self, *args):
        pass


class TestNotifier(unittest.TestCase):
    def test_it_posts_the_name_and_text_with_the_token_and_gives_back_the_status(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeNotify)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            FakeNotify.seen, FakeNotify.answers = [], [200, 429, 404]
            post = outputs.notifier("test-token", f"http://127.0.0.1:{server.server_address[1]}/notify")
            self.assertEqual([post("me", "hello"), post("me", "again"), post("nobody", "x")], [200, 429, 404])
            self.assertEqual(FakeNotify.seen[0], ("Bearer test-token", {"to": "me", "text": "hello"}))
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(post("me", "nobody is listening now"), outputs.DOWN)      # refused outright: certainly not sent


if __name__ == "__main__":
    unittest.main()
