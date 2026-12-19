"""Tests for the web server, over real HTTP on a spare port: health, the two doors (a text coming
in, the agent using a tool), and the page people sign in to."""
import json
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import reminder
import web
from accounts import ATTEMPTS, Accounts
from fakes import World, daily

TOKEN, RUN = "textbot-token", "this-runs-token"
HERE = Path(__file__).resolve().parent
ME, FRIEND = ("+15550100199", "my password"), ("+15550100123", "their password")     # made-up numbers


class TestPublic(unittest.TestCase):
    """The public server, the one Funnel passes the internet to: the page and its /api/ only."""

    def setUp(self):
        self.world = World()
        self.accounts = Accounts(Path(tempfile.mkdtemp()) / "accounts.json", rounds=1000)
        self.accounts.add("me", *ME)
        engine = self.world.engine
        page = web.Page(web.folder(HERE / "web"), self.accounts, {"/api/me": engine.mine}, engine.report, {"/api/create": engine.create})
        self.server = web.serve(0, {"/health": engine.health, "/api/templates": lambda: [reminder.TEMPLATE]},
                                page=page, origin="https://pages.example")
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, path, data=None, token="", method=None, headers=()):
        body = json.dumps(data).encode() if data is not None else None
        request = urllib.request.Request(self.url + path, data=body, method=method,
                                         headers={"Authorization": f"Bearer {token}", "Host": "mac.example.ts.net", **dict(headers)})
        try:
            with urllib.request.urlopen(request, timeout=3) as r:
                return r.status, dict(r.headers), r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read().decode()

    def test_the_doors_are_not_here_whatever_is_sent(self):
        for path in ("/message", "/tool"):
            self.assertEqual(self.ask(path, {"from": "me", "text": "hi"}, token=TOKEN)[0], 404)
        with self.assertRaises(ValueError):
            web.serve(0, {}, {"/message": ((TOKEN,), lambda data: (200, {}))}, origin="https://pages.example")

    def test_the_page_and_its_api_answer_from_another_name_and_to_its_own_site_only(self):
        status, headers, body = self.ask("/api/templates")
        self.assertEqual((status, headers["Access-Control-Allow-Origin"]), (200, "https://pages.example"))
        status, headers, _ = self.ask("/api/create", method="OPTIONS")
        self.assertEqual(status, 204)
        self.assertEqual(headers["Access-Control-Allow-Headers"], "Authorization, Content-Type")
        signed = json.loads(self.ask("/api/sign-in", {"number": ME[0], "password": ME[1]})[2])["token"]
        status, _, body = self.ask("/api/create", {"entries": [daily("stretch")]}, token=signed)
        self.assertEqual((status, json.loads(body)["id"]), (200, 1))

    def test_one_callers_guesses_dont_lock_out_another(self):
        stranger = {"X-Forwarded-For": "203.0.113.9"}
        for _ in range(ATTEMPTS):
            self.ask("/api/sign-in", {"number": ME[0], "password": "guess"}, headers=stranger)
        self.assertEqual(self.ask("/api/sign-in", {"number": ME[0], "password": ME[1]}, headers=stranger)[0], 429)
        # Making up an earlier address doesn't help: only the last one, which Funnel adds, counts.
        self.assertEqual(self.ask("/api/sign-in", {"number": ME[0], "password": ME[1]},
                                  headers={"X-Forwarded-For": "198.51.100.1, 203.0.113.9"})[0], 429)
        self.assertEqual(self.ask("/api/sign-in", {"number": ME[0], "password": ME[1]}, headers={"X-Forwarded-For": "198.51.100.7"})[0], 200)

    def test_only_so_many_connections_at_once(self):
        import socket
        held = [socket.create_connection(("127.0.0.1", self.server.server_address[1])) for _ in range(web.CONNECTIONS["public"])]
        self.addCleanup(lambda: [s.close() for s in held])
        time.sleep(0.2)
        one_more = socket.create_connection(("127.0.0.1", self.server.server_address[1]))
        one_more.settimeout(2)
        self.assertEqual(one_more.recv(1), b"")       # closed straight away, not left waiting
        one_more.close()
        held.pop().close()
        time.sleep(0.2)
        self.assertEqual(self.ask("/api/templates")[0], 200)     # a slot freed up


class TestWeb(unittest.TestCase):
    def setUp(self):
        self.world = World()
        self.reports = []
        self.world.engine.report = lambda name, data: self.reports.append((name, data))
        self.accounts = Accounts(Path(tempfile.mkdtemp()) / "accounts.json", rounds=1000)
        self.accounts.add("me", *ME)
        self.accounts.add("friend", *FRIEND)
        engine = self.world.engine
        self.server = web.serve(0, {"/health": engine.health, "/api/templates": lambda: [reminder.TEMPLATE]},
                                {"/message": ((TOKEN, RUN), engine.message), "/tool": ((RUN,), engine.tool_call)},
                                web.Page(web.folder(HERE / "web"), self.accounts, {"/api/me": engine.mine}, engine.report,
                                         {"/api/create": engine.create}))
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

    def test_a_text_comes_in_and_the_agents_tool_call_comes_back_through_the_other_door(self):
        self.world.orchestra.sorts = ["new", "none"]
        self.world.orchestra.script = ["What time?"]
        status, _, body = self.ask("/message", {"from": "Me", "text": "remind me to stretch", "recent": []})
        self.assertEqual((status, json.loads(body)["reply"], json.loads(body)["note"]["category"]), (200, "What time?", "asked"))
        self.assertEqual(json.loads(self.ask("/message", {"from": "me", "text": "hello!"}, token=RUN)[2])["reply"], None)   # say.py's token works too
        call = {"session": "session-1", "person": "me", "tool": "set_reminder", "arguments": {"entries": [daily()]}}
        self.assertIn("Drafted", json.loads(self.ask("/tool", call, token=RUN)[2])["result"])
        self.assertEqual(self.world.engine.book.of("me")[0]["draft"], [daily()])

    def test_the_doors_need_their_tokens_and_a_json_object(self):
        good = {"from": "me", "text": "remind me"}
        self.assertEqual(self.ask("/message", good, token="wrong")[0], 401)
        self.assertEqual(self.ask("/message", good, token="")[0], 401)
        self.assertEqual(self.ask("/tool", {"session": "s", "person": "me", "tool": "cancel_reminder"}, token=TOKEN)[0], 401)   # textbot can't use the agent's door
        self.assertEqual(self.ask("/tool", {"session": "s"}, token=RUN)[0], 400)
        self.assertEqual(self.ask("/message", raw=b"hello")[0], 400)
        self.assertEqual(self.ask("/message", raw=b"x" * (web.MAX_BODY + 1))[0], 400)
        self.assertEqual(self.ask("/message", {"from": "me"})[0], 400)
        self.assertEqual(self.ask("/elsewhere", good)[0], 404)
        self.assertEqual(self.world.orchestra.asked, [])               # none of these reached the model

    def test_a_request_addressed_to_another_name_is_refused(self):
        # A web page elsewhere can point its own name at 127.0.0.1 to read a local server through
        # the browser. Such a request carries that page's name, not ours.
        request = urllib.request.Request(self.url + "/health", headers={"Host": "evil.example:8796"})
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

    def test_each_person_sees_their_own_reminders_and_nobody_elses(self):
        self.world.set("me", [daily("gym")])
        self.world.minutes(6)
        status, signed = self.sign_in("(555) 010-0199", ME[1])
        self.assertEqual(status, 200)
        mine = json.loads(self.ask("/api/me", token=signed["token"])[2])
        self.assertEqual((mine["name"], mine["stopped"], mine["now"]), ("me", False, "2026-12-14T09:06"))
        self.assertEqual(mine["reminders"], [{"id": 1, "state": "set", "sends": ['"gym" every day at 9:05 AM'], "next": "2026-12-15T09:05",
                                              "sent": [{"at": "2026-12-14T09:05", "text": "gym", "result": "sent"}]}])
        theirs = json.loads(self.ask("/api/me", token=self.sign_in(*FRIEND)[1]["token"])[2])
        self.assertEqual((theirs["name"], theirs["reminders"]), ("friend", []))
        # Signing out ends it.
        self.assertEqual(self.ask("/api/sign-out", {}, token=signed["token"])[0], 200)
        self.assertEqual(self.ask("/api/me", token=signed["token"])[0], 401)

    def test_making_a_reminder_on_the_page_needs_a_sign_in_and_is_yours(self):
        entries = {"entries": [daily("stretch", "07:00", ["mon", "wed"])]}
        self.assertEqual(self.ask("/api/create", entries, token="")[0], 401)
        signed = self.sign_in(*ME)[1]["token"]
        self.assertEqual(self.ask("/api/create", raw=b"[1]", token=signed)[0], 400)
        status, _, body = self.ask("/api/create", entries, token=signed)
        self.assertEqual((status, json.loads(body)), (200, {"id": 1, "words": '#1: "stretch" every Mon and Wed at 7:00 AM'}))
        self.assertEqual(json.loads(self.ask("/api/me", token=signed)[2])["reminders"][0]["state"], "set")
        self.assertEqual(self.world.engine.book.of("friend"), [])
        self.assertEqual(self.reports[-1], ("subroutine_made", {"entries": 1, "from": "page"}))

    def test_too_many_sign_in_tries_are_refused(self):
        for _ in range(ATTEMPTS):
            self.sign_in(ME[0], "wrong")
        self.assertEqual(self.sign_in(*ME)[0], 429)

    def test_the_templates_there_are(self):
        templates = json.loads(self.ask("/api/templates", token="")[2])
        self.assertEqual([(t["id"], t["name"]) for t in templates], [("text-reminder", "Text reminder")])
        # every blank in the sentence is a parameter with options, and the text to the bot names them all
        template = templates[0]
        names = {p["name"]: p for p in template["parameters"]}
        blanks = [part["blank"] for part in template["sentence"] if isinstance(part, dict)]
        self.assertEqual(blanks, ["time", "days", "message"])
        self.assertTrue(all(names[b].get("options") or names[b].get("picker") for b in blanks))
        self.assertEqual(names["days"]["picker"], "days")     # every day of the week, or one date
        self.assertEqual((names["message"]["picker"], names["message"]["max"]), ("text", reminder.MAX_TEXT))
        self.assertEqual(names["time"]["picker"], "time")     # hour, minute and AM/PM
        self.assertEqual(template["say"].format(time="6 am", days="every weekday",
                                                message=names["message"]["example"]),
                         "every weekday at 6 am text me: stretch")

    def test_absurdly_nested_json_is_just_a_bad_request(self):
        self.assertEqual(self.ask("/message", raw=b"[" * 8000)[0], 400)

    def test_with_no_token_set_nothing_can_post(self):
        server = web.serve(0, {}, {"/message": (("",), lambda data: (200, {}))})
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/message", data=b"{}", headers={"Authorization": "Bearer "})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=3)
        self.assertEqual(caught.exception.code, 401)


if __name__ == "__main__":
    unittest.main()
