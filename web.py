"""The engine's small web servers, on 127.0.0.1 only. Two of them, on two ports:

  - the local one (PORT): everything below. Only this Mac can reach it, and it refuses any
    request addressed to another name.
  - the public one (PAGE_PORT): the page and its /api/ only, for Tailscale Funnel to pass on from
    the internet. The doors (/message, /tool) aren't on it at all, so nothing outside can reach
    them, whatever it sends. Its callers are told apart by the address Funnel adds, so one
    stranger's sign-in guesses don't lock anyone else out.

Each server takes a limited number of connections at once and drops one that goes quiet, so a
flood can't take over the engine, which also sends the reminders.

    GET  /               the page: sign in, your subroutines, and the templates (the files in web/)
    GET  /health         "ok" or "issues: ...", for monitor-hub
    GET  /api/templates  the subroutine templates, each described like a technical document
    GET  /api/me         the signed-in person's own reminders (needs their sign-in token)
    POST /api/sign-in    {"number", "password"} -> {"token"}
    POST /api/sign-out   ends that sign-in
    POST /api/create     a reminder made from a template on the page (needs their sign-in token)
    POST /message        a text someone sent (needs the token the engine shares with textbot, or this run's own)
    POST /tool           the agent using a tool, passed on from orchestra (needs this run's own token)
"""
import hmac
import json
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional

from accounts import TooManyError

MAX_BODY = 16384   # bytes of JSON we're willing to read
CONNECTIONS = {"local": 64, "public": 32}   # connections served at once; one more is closed straight away
QUIET = {"local": 30, "public": 10}         # seconds a connection may sit silent before it's dropped
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}
# The page may load scripts, styles and data from this server only. Its sign-in token sits in the
# browser's storage, where an injected script could read it; this is the guard against one running.
POLICY = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
OK, BAD_REQUEST, UNAUTHORIZED, FORBIDDEN, NOT_FOUND, TOO_MANY = 200, 400, 401, 403, 404, 429


def folder(path):
    """The page's files, read once: {"/app.js": (content type, bytes)}. "/" is index.html."""
    files = {"/" + f.name: (TYPES[f.suffix], f.read_bytes()) for f in sorted(Path(path).iterdir()) if f.suffix in TYPES}
    files["/"] = files["/index.html"]
    return files


@dataclass
class Page:
    """What the page people sign in to needs."""
    files: dict                      # its files, from folder()
    accounts: object                 # who can sign in (accounts.Accounts)
    mine: dict                       # {path: function(account) -> dict}: what a signed-in person can ask for
    report: Optional[Callable] = None    # report(name, data), to tell catseye about sign-ins
    acts: dict = field(default_factory=dict)    # {path: function(account, data) -> (status, dict)}: what they can do


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.timeout = QUIET[self.server.kind]
        super().setup()

    def local(self):
        """Whether the request may be answered. The local server answers only requests addressed
        to this Mac by its local name: a web page elsewhere that tricks a browser into calling it
        arrives with its own site's name, and is refused. The public server is meant to be
        reached from elsewhere, and holds nothing more than the internet may see."""
        if self.server.site.origin:
            return True
        here = self.server.server_address[1]
        return self.headers.get("Host", "") in (f"127.0.0.1:{here}", f"localhost:{here}")

    def caller(self):
        """Who is asking, for counting sign-in tries. On the public server, the address Funnel adds
        last to X-Forwarded-For (earlier entries could be anything the caller made up)."""
        if not self.server.site.origin:
            return "here"
        forwarded = self.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
        return forwarded or self.client_address[0]

    def bearer(self):
        header = self.headers.get("Authorization", "")
        return header[len("Bearer "):] if header.startswith("Bearer ") else ""

    def body(self):
        """The request's JSON object, or None if it isn't one of a sane size."""
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= MAX_BODY:
                raise ValueError
            data = json.loads(self.rfile.read(length))
        except (ValueError, RecursionError):     # not JSON, or nested absurdly deep
            return None
        return data if isinstance(data, dict) else None

    def do_GET(self):
        site, page = self.server.site, self.server.site.page
        if not self.local():
            return self.answer(FORBIDDEN, "not from here")
        if page and self.path in page.files:
            kind, data = page.files[self.path]
            return self.answer(OK, data, kind)
        if page and self.path in page.mine:
            account = page.accounts.who(self.bearer())
            if not account:
                return self.answer(UNAUTHORIZED, {"error": "sign in first"})
            return self.answer(OK, page.mine[self.path](account))
        if self.path not in site.gets:
            return self.answer(NOT_FOUND, "not found")
        return self.answer(OK, site.gets[self.path]())

    def do_POST(self):
        site, page = self.server.site, self.server.site.page
        if not self.local():
            return self.answer(FORBIDDEN, {"error": "not from here"})
        if page and self.path == "/api/sign-in":
            return self.answer(*self.sign_in(page))
        if page and self.path == "/api/sign-out":
            page.accounts.sign_out(self.bearer())
            return self.answer(OK, {})
        if page and self.path in page.acts:
            account = page.accounts.who(self.bearer())
            if not account:
                return self.answer(UNAUTHORIZED, {"error": "sign in first"})
            data = self.body()
            if data is None:
                return self.answer(BAD_REQUEST, {"error": "send a JSON object"})
            return self.answer(*page.acts[self.path](account, data))
        if self.path not in site.posts:
            return self.answer(NOT_FOUND, {"error": "not found"})
        tokens, respond = site.posts[self.path]
        # compare_digest takes the same time wherever the first difference is, so timing can't leak a token.
        if not any(token and hmac.compare_digest(self.bearer().encode(), token.encode()) for token in tokens):
            return self.answer(UNAUTHORIZED, {"error": "bad token"})
        data = self.body()
        if data is None:
            return self.answer(BAD_REQUEST, {"error": "send a JSON object"})
        return self.answer(*respond(data))

    def sign_in(self, page):
        data = self.body()
        if data is None or not isinstance(data.get("number"), str) or not isinstance(data.get("password"), str):
            return BAD_REQUEST, {"error": "send your phone number and password"}
        try:
            signed = page.accounts.sign_in(data["number"], data["password"], self.caller())
        except TooManyError:
            return TOO_MANY, {"error": "Too many tries. Wait a minute, then try again."}
        if page.report:
            page.report("sign_in", {"ok": bool(signed)})
        if not signed:
            return UNAUTHORIZED, {"error": "That number and password don't match."}
        return OK, {"token": signed}

    def do_OPTIONS(self):
        """The browser asking first whether the page on GitHub Pages may call the public server."""
        if not self.server.site.origin:
            return self.answer(NOT_FOUND, "not found")
        self.send_response(204)
        self.cross_site()
        self.send_header("Access-Control-Allow-Methods", "GET, POST")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def cross_site(self):
        """On the public server, let the page's own site (and only it) read the answers."""
        if self.server.site.origin:
            self.send_header("Access-Control-Allow-Origin", self.server.site.origin)
            self.send_header("Vary", "Origin")

    def answer(self, status, body, kind=None):
        if isinstance(body, bytes):
            data = body
        else:
            kind = "text/plain; charset=utf-8" if isinstance(body, str) else "application/json"
            data = (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Security-Policy", POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")     # nothing a person sees is kept by the browser
        self.cross_site()
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass   # monitor-hub asks every few seconds; don't fill the log


@dataclass
class Site:
    """Everything the handler answers from."""
    gets: dict
    posts: dict
    page: Optional[Page]
    origin: Optional[str] = None     # the public server's: the one site whose page may call it


class Server(ThreadingHTTPServer):
    """A thread per connection, but only so many at once: past that, a new one is closed at once."""

    def __init__(self, address, kind):
        self.kind = kind
        self.slots = threading.BoundedSemaphore(CONNECTIONS[kind])
        super().__init__(address, Handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def serve(port, gets, posts=None, page=None, origin=None):
    """Answer on 127.0.0.1:port, in a background thread.

    `gets`: {path: function() -> text or a dict (sent as JSON)}.
    `posts`: {path: (tokens, function(data) -> (status, dict))}. A request needs
    "Authorization: Bearer <one of that path's tokens>".
    `page`: a Page. With it, the page is served and people can sign in.
    `origin`: makes this the public server, which the page at that site (e.g.
    "https://adgnvtefc.github.io") may call. It can't have posts: the doors stay local.
    """
    if origin and posts:
        raise ValueError("the doors (posts) are never on the public server")
    server = Server(("127.0.0.1", port), "public" if origin else "local")
    server.site = Site(gets, posts or {}, page, origin)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
