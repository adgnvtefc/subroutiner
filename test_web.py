"""Tests for the web server, over real HTTP on a spare port: health, the status page's data, texts
from textbot, and the page people sign in to."""
import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import engine
import outputs
import triggers
import web
from accounts import ATTEMPTS, Accounts
from fakes import BY_TEXT, START, World, record, says, tool
from inputs import Textbot

TOKEN = "test-token"
HERE = Path(__file__).resolve().parent
ME, FRIEND = ("+15550100199", "my password"), ("+15550100123", "their password")     # made-up numbers


class TestWeb(unittest.TestCase):
    def setUp(self):
        self.world = World(BY_TEXT, says=[tool("schedule", repeat="daily", time="08:00", write="the weather", label="weather"), says("no")])
        textbot = Textbot(now=lambda: START)
        textbot.run(self.world.engine.handle)
        self.world.engine.report = lambda name, data: self.reports.append((name, data))
        self.reports = []
        self.accounts = Accounts(Path(tempfile.mkdtemp()) / "accounts.json", rounds=1000)
        self.accounts.add("me", *ME)
        self.accounts.add("friend", *FRIEND)
        self.server = web.serve(0, {"/health": self.world.engine.health, "/api/status": self.world.engine.snapshot, "/api/kinds": engine.kinds},
                                {"/message": textbot.post}, TOKEN,
                                web.Page(web.folder(HERE / "web"), self.accounts, {"/api/me": self.world.engine.mine}, self.world.engine.report))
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

    # The page, and signing in

    def sign_in(self, number, password):
        status, _, body = self.ask("/api/sign-in", {"number": number, "password": password}, token="")
        return status, json.loads(body)

    def test_the_page_and_its_files_are_served_and_may_only_load_from_here(self):
        for path, kind in (("/", "text/html"), ("/app.js", "text/javascript"), ("/style.css", "text/css")):
            request = urllib.request.urlopen(self.url + path, timeout=3)
            self.assertEqual((request.status, request.headers["Content-Type"]), (200, f"{kind}; charset=utf-8"), path)
            self.assertIn("default-src 'self'", request.headers["Content-Security-Policy"])
        self.assertIn(b"<title>subroutiner</title>", urllib.request.urlopen(self.url + "/", timeout=3).read())
        self.assertNotIn(b"<script>", (HERE / "web" / "index.html").read_bytes())     # the policy would refuse a script written into the page

    def test_your_subroutines_need_a_sign_in(self):
        self.assertEqual(self.ask("/api/me", token="")[0], 401)
        self.assertEqual(self.ask("/api/me", token="made-up")[0], 401)
        self.assertEqual(self.ask("/api/me", token=TOKEN)[0], 401)          # textbot's token is not a person's sign-in
        self.assertEqual(self.sign_in(ME[0], "wrong"), (401, {"error": "That number and password don't match."}))
        self.assertEqual(self.sign_in("+15550100100", ME[1]), (401, {"error": "That number and password don't match."}))
        self.assertEqual(self.ask("/api/sign-in", {"number": 5, "password": None}, token="")[0], 400)
        self.assertEqual(self.reports, [("sign_in", {"ok": False}), ("sign_in", {"ok": False})])

    def test_each_person_sees_their_own_subroutines_and_nobody_elses(self):
        self.ask("/message", {"from": "me", "text": "text me the weather every morning at 8"})
        status, signed = self.sign_in("(555) 010-0199", ME[1])
        self.assertEqual(status, 200)
        mine = json.loads(self.ask("/api/me", token=signed["token"])[2])
        self.assertEqual((mine["name"], mine["can_text"], mine["stopped"], mine["unowned"]), ("me", True, False, []))
        self.assertEqual([(s["name"], s["label"], s["stage"]) for s in mine["subroutines"]], [("#1", "weather", "waiting")])
        theirs = json.loads(self.ask("/api/me", token=self.sign_in(*FRIEND)[1]["token"])[2])
        self.assertEqual((theirs["name"], theirs["can_text"], theirs["subroutines"], theirs["waiting"], theirs["recent"]), ("friend", False, [], [], []))
        # Signing out ends it.
        self.assertEqual(self.ask("/api/sign-out", {}, token=signed["token"])[0], 200)
        self.assertEqual(self.ask("/api/me", token=signed["token"])[0], 401)

    def test_an_operator_also_sees_the_pipelines_that_belong_to_no_one(self):
        self.accounts.add("me", ME[0], ME[1], operator=True)
        mine = json.loads(self.ask("/api/me", token=self.sign_in(*ME)[1]["token"])[2])
        self.assertEqual([s["name"] for s in mine["unowned"]], ["by-text"])

    def test_a_hand_written_pipeline_with_an_owner_is_on_that_persons_page(self):
        world = World({**record("stretch", {"type": "daily", "at": "15:00"}), "owner": "friend", "label": "stretch break"})
        mine = world.engine.mine({"name": "friend", "operator": False})
        self.assertEqual([(s["label"], s["texted"], s["trigger"]["when"]) for s in mine["subroutines"]], [("stretch break", False, "every day at 3:00 PM")])
        self.assertEqual(world.engine.mine({"name": "me", "operator": False})["subroutines"], [])

    def test_too_many_sign_in_tries_are_refused(self):
        for _ in range(ATTEMPTS):
            self.sign_in(ME[0], "wrong")
        self.assertEqual(self.sign_in(*ME)[0], 429)

    def test_the_kinds_page_describes_every_part_the_engine_has(self):
        kinds = json.loads(self.ask("/api/kinds", token="")[2])
        self.assertEqual(set(kinds["parts"]["trigger"]), set(triggers.TIMED) | {"message"})
        self.assertEqual(set(kinds["parts"]["process"]), set(engine.PROCESSES))
        self.assertEqual(set(kinds["parts"]["output"]), set(outputs.OUTPUTS))
        self.assertEqual([k["title"] for k in kinds["by_text"]], ["A reminder", "A repeating text", "A text written fresh each time"])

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
