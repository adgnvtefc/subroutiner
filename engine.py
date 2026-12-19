"""subroutiner's engine: it keeps people's reminders, and texts each one when its time comes.

Usage: python3 engine.py ~/.subroutiner        (the folder its files are kept in)

    every minute     sends every reminder entry that is due (tick)
    POST /message    a text someone sent, handed over by textbot or say.py (incoming.py decides where it goes)
    POST /tool       the agent using one of its tools, passed on from orchestra by tools.py
    GET  /           the page: sign in, see your own reminders, make one from a template (web.py, web/)
    GET  /health     "ok" or "issues: ...", for monitor-hub

All of that is on PORT, which only this Mac can reach. The page and its /api/ are also on
PAGE_PORT, the public server for Tailscale Funnel, which the page on PAGE_ORIGIN may call.

A reminder is made in a conversation with the "reminders" agent, which orchestra runs in the
person's own symphony: one session per reminder. The agent can only ask for four things (the
tools below), and the engine checks every one: the agent never touches the book itself.
A reminder can also be made on the page, from a template (create). It has no session until its
owner first texts about it; that conversation becomes its session.
"""
import json
import os
import secrets
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import catseye
import env
import incoming
import orchestra
import reminder
import textbot
import web
from accounts import Accounts
from book import Book

LATE = timedelta(minutes=60)    # a text this late isn't sent at all (the Mac was asleep, or textbot was down)
RECENT = 600                    # seconds a failure stays in /health
BEHIND = 150                    # seconds without a tick before /health says the clock fell behind
KEPT = 5                        # how many sent texts a reminder remembers
ORIGIN = "https://adgnvtefc.github.io"     # where the page is published: the one site that may call the public server


class Engine:
    def __init__(self, book, send=None, asks=orchestra, now=datetime.now):
        """`send(to, text, note)` texts a person (textbot.sender), or None when the engine isn't
        linked to textbot. `asks` is how it reaches orchestra. `now` is the clock (tests set it)."""
        self.book, self.send, self.orchestra, self.now = book, send, asks, now
        self.report = lambda name, data: None   # tells catseye that something happened; main() sets the real one
        self.acts = {}        # session -> the tools the agent used in the turn that is running
        self.adopting = {}    # person -> a reminder made on the page, whose first session is starting
        self.troubles = {}    # what failed lately -> when, for /health
        self.beat = time.time()
        with book.lock:       # a text that was on its way out when the engine last stopped may have gone: never resend it
            for r in book.data["reminders"]:
                for entry in r["entries"]:
                    if "sending" in entry:
                        entry["last"] = entry.pop("sending")
            book.save()

    # ---- the agent's four tools -------------------------------------------------------------

    def tool(self, session, person, name, arguments):
        """The agent, in `session` of `person`'s symphony, used a tool. Returns what it's told back.
        The session decides which reminder this is about, and the symphony whose it is; the
        model chooses neither."""
        with self.book.lock:
            mine = self.book.by_session(session)
            if mine is None and person in self.adopting:     # a reminder made on the page: this is its session now
                mine = self.adopting.pop(person)
                mine["session"] = session
            try:
                result = self.use(name, arguments, mine, session, person)
            except ValueError as wrong:
                return f"Error: {wrong}"
            self.acts.setdefault(session, []).append(name)
            self.book.save()
        return result

    def use(self, name, arguments, mine, session, person):
        stamp = self.now().isoformat(timespec="minutes")
        if name == "set_reminder":
            entries = reminder.check(arguments.get("entries"), self.now())
            mine = mine or self.book.add(person, session, stamp)
            mine["draft"], mine["shown"] = entries, False
            return f"Drafted as reminder #{mine['id']}. The person is now shown exactly what you wrote and asked to reply yes. End your turn."
        if name == "confirm_reminder":
            if not mine or not mine["draft"]:
                raise ValueError("there is no draft to confirm: use set_reminder first")
            if not mine["shown"]:
                raise ValueError("the person hasn't seen this draft yet: end your turn, and they will be shown it")
            # "last" starts at now: an entry never sends for a time before the person said yes to it
            mine["entries"], mine["draft"], mine["cancelled"] = [dict(e, last=stamp) for e in mine["draft"]], None, False
            self.report("subroutine_made", {"entries": len(mine["entries"]), "from": "text"})
            return "Set."
        if name == "cancel_reminder":
            if not mine:
                raise ValueError("this conversation has no reminder to cancel")
            mine["cancelled"], mine["draft"] = True, None
            self.report("subroutine_cancelled", {})
            return "Cancelled."
        if name == "not_about_reminders":
            return "Understood. The message goes to the ordinary chatbot instead. End your turn."
        raise ValueError(f"there is no tool {name!r}")

    def did(self, session):
        """The last thing the agent did with its tools in the turn that just ended, or None."""
        acts = self.acts.pop(session, [])
        return acts[-1] if acts else None

    def show(self, mine):
        """The person is being shown this reminder's draft, so from now on they can say yes to it.
        The first time, the session is told which reminder it is: the book points at the
        session, and the session at the reminder."""
        with self.book.lock:
            first = not mine.get("linked")
            mine["shown"] = mine["linked"] = True
            self.book.save()
        if first:
            self.note(mine, f"This session is reminder #{mine['id']} for {mine['owner']}.")

    def note(self, mine, text):
        """Write a line into the reminder's session in orchestra. If orchestra can't be reached
        the line is lost, and nothing else is held up by it. A reminder made on the page has no
        session yet, so there is nowhere to write."""
        if not mine["session"]:
            return
        try:
            self.orchestra.note(mine["owner"], mine["session"], text)
        except Exception as e:
            self.failed("a note to orchestra", e)

    # ---- every minute -----------------------------------------------------------------------

    def tick(self):
        """Send every entry whose time has come and hasn't been dealt with."""
        now, self.beat = self.now(), time.time()
        with self.book.lock:
            due = [(r, entry, reminder.times(entry, now)[0]) for r in self.book.data["reminders"]
                   if not r["cancelled"] and r["owner"] not in self.book.data["stopped"] for entry in r["entries"]]
            due = [(r, entry, when) for r, entry, when in due if when and when.isoformat(timespec="minutes") > entry["last"]]
        for r, entry, when in due:
            self.deliver(r, entry, when, now)

    def deliver(self, mine, entry, when, now):
        stamp = when.isoformat(timespec="minutes")
        if now - when > LATE:
            result = "missed"
        elif self.send is None:
            result = "not linked to textbot"
        else:
            with self.book.lock:     # written down before the send: if the engine stops right here,
                entry["sending"] = stamp     # the text counts as possibly sent, and never goes twice
                self.book.save()
            result = self.send(mine["owner"], entry["text"], {"category": "delivered", "reminder": mine["id"], "session": mine["session"]})
        with self.book.lock:
            entry.pop("sending", None)
            if result != "later":        # "later": certainly not sent, so it stays due and is tried again next minute
                entry["last"] = stamp
                mine["sent"] = (mine["sent"] + [{"at": stamp, "text": entry["text"], "result": result}])[-KEPT:]
            self.book.save()
        if result == "sent":
            self.note(mine, f'Sent {reminder.day(when)} at {reminder.clock(when)}: "{entry["text"]}"')
        if result in ("unsure", "refused"):     # "later" is ordinary (textbot spaces texts 5 minutes apart) and is retried
            self.failed(f"sending a text ({result})")
        if result != "later":
            self.report("subroutine_ran", {"ok": result == "sent"})

    # ---- small things the rest asks for -----------------------------------------------------

    def stop(self, person, stopped):
        with self.book.lock:
            people = set(self.book.data["stopped"])
            (people.add if stopped else people.discard)(person)
            self.book.data["stopped"] = sorted(people)
            self.book.save()

    def state(self, mine):
        """Where a reminder is, as one of four words."""
        if mine["cancelled"]:
            return "cancelled"
        if not mine["entries"]:
            return "not set yet"
        return "set" if self.next(mine) else "finished"

    def next(self, mine):
        """When the reminder next sends something, or None."""
        coming = [reminder.times(entry, self.now())[1] for entry in mine["entries"]]
        return min((when for when in coming if when), default=None)

    def words(self, mine, draft=False):
        """A reminder in words, from the book: its number, then each thing it sends and when."""
        lines = [reminder.describe(entry) for entry in (mine["draft"] if draft else mine["entries"]) or []]
        return f"#{mine['id']}: {lines[0]}" if len(lines) == 1 else "\n".join([f"#{mine['id']}:", *(f"- {line}" for line in lines)])

    def failed(self, what, error=None):
        """Remember that something failed, for /health. Only the kind of error is printed: its
        words could quote a person's text. Returns None."""
        self.troubles[what] = time.time()
        print(f"{what} failed{f' ({type(error).__name__})' if error else ''}", file=sys.stderr, flush=True)

    def health(self):
        issues = [what for what, at in self.troubles.items() if time.time() - at < RECENT]
        if time.time() - self.beat > BEHIND:
            issues.append("the clock fell behind")
        if self.send is None:
            issues.append("not linked to textbot, so nothing can be sent")
        return "issues: " + "; ".join(issues) if issues else "ok"

    # ---- the doors ---------------------------------------------------------------------------

    def message(self, data):
        """POST /message: {"from": name, "text": ..., "recent": [notes]} -> {"reply", "note"}."""
        if not isinstance(data.get("from"), str) or not isinstance(data.get("text"), str) or not data["text"].strip():
            return 400, {"error": 'send {"from": name, "text": message}'}
        recent = [note for note in data.get("recent") or [] if isinstance(note, dict)]
        return 200, incoming.handle(self, data["from"].strip().lower(), data["text"], recent)

    def tool_call(self, data):
        """POST /tool: {"session", "person", "tool", "arguments"} -> {"result"}."""
        if not all(isinstance(data.get(key), str) for key in ("session", "person", "tool")):
            return 400, {"error": 'send {"session", "person", "tool", "arguments"}'}
        arguments = data.get("arguments") if isinstance(data.get("arguments"), dict) else {}
        return 200, {"result": self.tool(data["session"], data["person"], data["tool"], arguments)}

    def create(self, account, data):
        """POST /api/create (signed in): {"entries": [...]} -> a reminder, set at once: pressing
        Create on the page is the person's yes. Checked like the agent's (reminder.check)."""
        with self.book.lock:
            try:
                entries = reminder.check(data.get("entries"), self.now())
            except ValueError as wrong:
                return 400, {"error": str(wrong)}
            stamp = self.now().isoformat(timespec="minutes")
            mine = self.book.add(account["name"], None, stamp)
            # "last" starts at now, as with a yes by text: nothing sends for a time before it was made
            mine["entries"] = [dict(entry, last=stamp) for entry in entries]
            self.book.save()
        self.report("subroutine_made", {"entries": len(entries), "from": "page"})
        return 200, {"id": mine["id"], "words": self.words(mine)}

    def mine(self, account):
        """GET /api/me: the signed-in person's own reminders, newest first, in words."""
        with self.book.lock:
            rows = [{"id": r["id"], "state": self.state(r),
                     "sends": [reminder.describe(entry) for entry in r["entries"] or r["draft"] or []],
                     "next": (self.next(r) or datetime.min).isoformat(timespec="minutes") if self.state(r) == "set" else None,
                     "sent": r["sent"][-3:]} for r in reversed(self.book.of(account["name"]))]
            return {"name": account["name"], "now": self.now().isoformat(timespec="minutes"),
                    "stopped": account["name"] in self.book.data["stopped"], "reminders": rows}


def main(home):
    home = Path(home).expanduser()
    home = home if home.is_dir() else home.parent     # launchd may still name a file in the folder
    token = env.load(home / "env").get("TEXTBOT_TOKEN", "")     # shared with textbot; without it nothing is sent
    engine = Engine(Book(home / "book.json"), send=textbot.sender(token) if token else None)
    engine.report = catseye.reporter()
    port = int(os.environ.get("PORT", "8796"))
    run = secrets.token_urlsafe(32)     # this run's own token: the agent's tools and say.py read it from running.json
    env.write(home / "running.json", json.dumps({"url": f"http://127.0.0.1:{port}", "token": run}))
    page = web.Page(web.folder(Path(__file__).resolve().parent / "web"), Accounts(home / "accounts.json"),
                    {"/api/me": engine.mine}, engine.report, {"/api/create": engine.create})
    gets = {"/health": engine.health, "/api/templates": lambda: [reminder.TEMPLATE]}
    web.serve(port, gets, {"/message": ((token, run), engine.message), "/tool": ((run,), engine.tool_call)}, page)
    if os.environ.get("PAGE_PORT"):
        web.serve(int(os.environ["PAGE_PORT"]), gets, page=page, origin=os.environ.get("PAGE_ORIGIN", ORIGIN))
    print(f"keeping {len(engine.book.data['reminders'])} reminders; http://127.0.0.1:{port}/; "
          f"{'linked to textbot' if token else 'NOT linked to textbot: nothing can be sent'}", file=sys.stderr, flush=True)
    while True:
        try:
            engine.tick()
        except Exception as e:      # one bad minute must not stop the clock
            engine.failed("a tick", e)
        time.sleep(60 - datetime.now().second)     # wake just after each minute starts


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except KeyboardInterrupt:
        pass
