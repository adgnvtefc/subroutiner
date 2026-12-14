"""GET /health for monitor-hub: "ok", or "issues: <reason>" when the engine isn't doing its job.
No names or text in the answer: pipeline names may mention people.
"""
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BEHIND_SECONDS = 120   # no clock event for this long: the clock or the engine loop is stuck


class Status:
    def __init__(self, uses_clock, now=time.time):
        self.uses_clock = uses_clock
        self.now = now
        self.last_clock = now()   # counted from start, so a fresh start reports ok
        self.failing = set()      # pipelines whose last run failed
        self.lock = threading.Lock()

    def saw(self, event):
        if event.source == "clock":
            with self.lock:
                self.last_clock = self.now()

    def ran(self, pipeline, ok):
        with self.lock:
            (self.failing.discard if ok else self.failing.add)(pipeline)

    def report(self):
        with self.lock:
            issues = []
            if self.uses_clock and self.now() - self.last_clock > BEHIND_SECONDS:
                issues.append("clock fell behind")
            if self.failing:
                issues.append(f"{len(self.failing)} pipeline(s) failed on their last run")
        return "issues: " + "; ".join(issues) if issues else "ok"


def serve(status, port):
    """Answer /health on 127.0.0.1:port, in a background thread."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = status.report().encode() if self.path == "/health" else b"not found"
            self.send_response(200 if self.path == "/health" else 404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass   # monitor-hub asks every few seconds; don't fill the log

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
