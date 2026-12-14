"""The engine's one small web server, on 127.0.0.1 only: nothing off this Mac can reach it.

    GET  /health        "ok" or "issues: ...", for monitor-hub
    GET  /api/status    every subroutine and where it is, for monitor-hub's page
    POST /message       a text offered by textbot (needs the shared token)
"""
import hmac
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_BODY = 16384   # bytes of JSON we're willing to read


def serve(port, gets, posts=None, token=""):
    """Answer on 127.0.0.1:port, in a background thread.

    `gets`: {path: function() -> text or a dict (sent as JSON)}.
    `posts`: {path: function(data) -> (status, dict)}. Each needs "Authorization: Bearer <token>".
    """
    posts = posts or {}

    class Handler(BaseHTTPRequestHandler):
        timeout = 30     # seconds a connection may sit silent before it's dropped

        def local(self):
            """Whether the request was addressed to this Mac by its local name. A web page elsewhere
            that tricks a browser into calling us arrives with its own site's name, and is refused."""
            mine = self.server.server_address[1]
            return self.headers.get("Host", "") in (f"127.0.0.1:{mine}", f"localhost:{mine}")

        def do_GET(self):
            if not self.local():
                return self.answer(403, "not from here")
            if self.path not in gets:
                return self.answer(404, "not found")
            self.answer(200, gets[self.path]())

        def do_POST(self):
            if not self.local():
                return self.answer(403, {"error": "not from here"})
            if self.path not in posts:
                return self.answer(404, {"error": "not found"})
            header = self.headers.get("Authorization", "")
            given = header[len("Bearer "):] if header.startswith("Bearer ") else ""
            # compare_digest takes the same time wherever the first difference is, so timing can't leak the token.
            if not token or not hmac.compare_digest(given.encode(), token.encode()):
                return self.answer(401, {"error": "bad token"})
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 < length <= MAX_BODY:
                    raise ValueError
                data = json.loads(self.rfile.read(length))
            except (ValueError, RecursionError):     # not JSON, or nested absurdly deep
                return self.answer(400, {"error": "send a JSON object"})
            self.answer(*posts[self.path](data))

        def answer(self, status, body):
            kind = "text/plain; charset=utf-8" if isinstance(body, str) else "application/json"
            data = (body if isinstance(body, str) else json.dumps(body)).encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass   # monitor-hub asks every few seconds; don't fill the log

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
