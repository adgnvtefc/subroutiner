"""Tests for the web server, over real HTTP on a spare port: health, the status page's data, and texts from textbot."""
import json
import unittest
import urllib.error
import urllib.request

import web
from fakes import BY_TEXT, START, World, says, tool
from inputs import Textbot

TOKEN = "test-token"


class TestWeb(unittest.TestCase):
    def setUp(self):
        self.world = World(BY_TEXT, says=[tool("schedule", repeat="daily", time="08:00", write="the weather", label="weather"), says("no")])
        textbot = Textbot(now=lambda: START)
        textbot.run(self.world.engine.handle)
        self.server = web.serve(0, {"/health": self.world.engine.health, "/api/status": self.world.engine.snapshot},
                                {"/message": textbot.post}, TOKEN)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, path, data=None, token=TOKEN, raw=None):
        body = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
        request = urllib.request.Request(self.url + path, data=body, headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(request, timeout=3) as r:
                return r.status, r.headers["Content-Type"], r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.headers["Content-Type"], e.read().decode()

    def test_health(self):
        self.assertEqual(self.ask("/health"), (200, "text/plain; charset=utf-8", "ok"))
        self.assertEqual(self.ask("/nope")[0], 404)

    def test_a_text_from_textbot_makes_a_subroutine_and_the_status_shows_it(self):
        status, _, body = self.ask("/message", {"from": "me", "text": "text me the weather every morning at 8"})
        self.assertEqual((status, json.loads(body)), (200, {"reply": 'Set #1: "weather", every day at 8:00 AM. To remove it, text: cancel #1'}))
        status, kind, body = self.ask("/api/status")
        self.assertEqual((status, kind), (200, "application/json"))
        row = json.loads(body)["subroutines"][1]
        self.assertEqual((row["name"], row["label"], row["owner"], row["stage"], row["process"], row["output"]),
                         ("#1", "weather", "me", "waiting", "ask", {"type": "textbot", "to": "me"}))
        self.assertEqual(row["trigger"]["when"], "every day at 8:00 AM")
        # An ordinary text gets no reply, so textbot answers it itself.
        self.assertEqual(json.loads(self.ask("/message", {"from": "me", "text": "hello!"})[2]), {"reply": None})

    def test_a_message_needs_the_token_and_a_json_object(self):
        good = {"from": "me", "text": "remind me"}
        self.assertEqual(self.ask("/message", good, token="wrong")[0], 401)
        self.assertEqual(self.ask("/message", good, token="")[0], 401)
        self.assertEqual(self.ask("/message", raw=b"hello")[0], 400)
        self.assertEqual(self.ask("/message", raw=b"x" * (web.MAX_BODY + 1))[0], 400)
        self.assertEqual(self.ask("/message", {"from": "me"})[0], 400)
        self.assertEqual(self.ask("/elsewhere", good)[0], 404)
        self.assertEqual(self.world.asked, [])               # none of these reached the model

    def test_a_request_addressed_to_another_name_is_refused(self):
        # A web page elsewhere can point its own name at 127.0.0.1 to read a local server through
        # the browser. Such a request carries that page's name, not ours.
        for path in ("/api/status", "/health"):
            request = urllib.request.Request(self.url + path, headers={"Host": "evil.example:8796"})
            with self.assertRaises(urllib.error.HTTPError) as refused:
                urllib.request.urlopen(request, timeout=3)
            self.assertEqual(refused.exception.code, 403)
        local = urllib.request.Request(self.url.replace("127.0.0.1", "localhost") + "/health")
        self.assertEqual(urllib.request.urlopen(local, timeout=3).status, 200)

    def test_absurdly_nested_json_is_just_a_bad_request(self):
        self.assertEqual(self.ask("/message", raw=b"[" * 8000)[0], 400)

    def test_with_no_token_set_nothing_can_post(self):
        server = web.serve(0, {}, {"/message": lambda data: (200, {})}, "")
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/message", data=b"{}", headers={"Authorization": "Bearer "})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=3)
        self.assertEqual(caught.exception.code, 401)


if __name__ == "__main__":
    unittest.main()
