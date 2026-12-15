"""End to end: the real engine, started as its own program, with a stand-in model and a stand-in textbot.

A text asks for a reminder a minute from now. The engine must answer it, show it waiting, send
it once when the real clock gets there, remember it after a restart, and never send it again.
Nothing here reaches the real model, the real textbot or ~/.subroutiner: everything is in a
temporary folder and on ports picked for this run.

    python3 texted_reminder.py /path/to/subroutiner
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOKEN = "a-token-for-this-test-only"
WAIT = 150          # seconds: the reminder is due within two minutes
OK, UNAUTHORIZED = 200, 401
LATE_IN_THE_MINUTE = 50     # past this second, "the next minute" is too close to be sure of, so the one after is used


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def serve(answer):
    """A local server whose every POST is answered by answer(path, headers, body) -> (status, dict)."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            status, data = answer(self.path, self.headers, body)
            raw = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server.server_address[1]


def call(url, body=None, token=None):
    """GET, or POST when there's a body. Returns (status, the answer as text)."""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def until(what, check, seconds=WAIT):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return
        time.sleep(0.5)
    sys.exit(f"FAILED: never happened within {seconds} s: {what}")


def expect(what, got, wanted):
    if got != wanted:
        sys.exit(f"FAILED: {what}\n  got:    {got!r}\n  wanted: {wanted!r}")
    print(f"ok: {what}")


def main(app):
    home = Path(tempfile.mkdtemp())
    texts, asked = [], []

    def model(path, headers, body):
        """The stand-in model: asked about "remind me", it schedules a reminder for the next whole minute but one."""
        asked.append((path, headers.get("Authorization"), body))
        said = body["messages"][-1]["content"]
        if "remind me" not in said:
            return OK, {"choices": [{"finish_reason": "stop", "message": {"content": "no"}}]}
        now = datetime.now()
        due = now.replace(second=0, microsecond=0) + timedelta(minutes=2 if now.second > LATE_IN_THE_MINUTE else 1)
        arguments = {"repeat": "once", "date": due.strftime("%Y-%m-%d"), "time": due.strftime("%H:%M"), "say": "Reminder: stretch", "label": "stretch"}
        return OK, {"choices": [{"finish_reason": "tool_calls", "message": {"content": "", "tool_calls": [
            {"id": "call_1", "type": "function", "function": {"name": "schedule", "arguments": json.dumps(arguments)}}]}}]}

    def notify(path, headers, body):
        texts.append((headers.get("Authorization"), body))
        return OK, {"ok": True}

    (home / "pipelines.json").write_text(json.dumps({"inputs": ["clock", "textbot"], "pipelines": [
        {"name": "by-text", "trigger": {"type": "message", "source": "textbot", "from": ["carol"]},
         "process": {"type": "manage"}, "output": {"type": "reply"}}]}))
    (home / "env").write_text(f"TEXTBOT_TOKEN={TOKEN}\n")
    (home / "model.env").write_text("OMLX_API_KEY=a-model-key-for-this-test-only\n")
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    environment = {**os.environ, "PORT": str(port), "NOTIFY_URL": f"http://127.0.0.1:{serve(notify)}/notify",
                   "ORCHESTRA_URL": f"http://127.0.0.1:{serve(model)}/subroutiner/v1", "ORCHESTRA_ENV": str(home / "model.env"),
                   "CATSEYE_URL": ""}      # nothing is reported to the real catseye
    environment.pop("OMLX_API_KEY", None)

    def start():
        engine = subprocess.Popen(["/usr/bin/python3", "-u", str(Path(app) / "engine.py"), str(home / "pipelines.json")],
                                  env=environment, cwd=app, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def up():
            try:
                return call(f"{base}/health")[0] == OK
            except OSError:
                return False
        until("the engine answers /health", up, 20)
        return engine

    def status():
        return json.loads(call(f"{base}/api/status")[1])

    engine = start()
    try:
        expect("it's healthy", call(f"{base}/health"), (OK, "ok"))
        expect("a text with no token is refused", call(f"{base}/message", {"from": "carol", "text": "remind me to stretch"})[0], UNAUTHORIZED)
        expect("a text from someone not allowed gets no reply, and no model call",
               (call(f"{base}/message", {"from": "dave", "text": "remind me to stretch"}, TOKEN), len(asked)), ((OK, '{"reply": null}'), 0))
        expect("ordinary chat is handed back to textbot", call(f"{base}/message", {"from": "carol", "text": "how are you"}, TOKEN), (OK, '{"reply": null}'))
        code, answer = call(f"{base}/message", {"from": "carol", "text": "remind me to stretch in a minute"}, TOKEN)
        expect("a reminder is taken, and the reply says how to remove it",
               (code, json.loads(answer)["reply"].startswith('Set #1: "stretch", on '), json.loads(answer)["reply"].endswith(" To remove it, text: cancel #1")), (OK, True, True))
        expect("the model was reached through the gateway's address, with the model's key",
               (asked[-1][0], asked[-1][1]), ("/subroutiner/v1/chat/completions", "Bearer a-model-key-for-this-test-only"))
        row = status()["subroutines"][-1]
        expect("the page's data shows it waiting on its trigger", (row["name"], row["label"], row["stage"], row["output"]), ("#1", "stretch", "waiting", {"type": "textbot", "to": "carol"}))
        expect("nothing is sent before its time", texts, [])

        until("the reminder is sent when the clock gets there", lambda: texts)
        expect("it went to textbot's notify, to the person who asked, with the shared token",
               texts, [(f"Bearer {TOKEN}", {"to": "carol", "text": "Reminder: stretch"})])
        until("it shows as done", lambda: status()["subroutines"][-1]["stage"] == "done", 10)
        expect("the send is in the recent list, without its words", [(r["to"], r["from"], r["result"]) for r in status()["recent"]], [("carol", "#1", "sent")])
        expect("the book is readable by this account only", (home / "book.json").stat().st_mode & 0o777, 0o600)
    finally:
        engine.terminate()
        engine.wait(10)

    engine = start()
    try:
        expect("after a restart it's still there, done", [(s["name"], s["stage"]) for s in status()["subroutines"] if s["texted"]], [("#1", "done")])
        code, answer = call(f"{base}/message", {"from": "carol", "text": "STOP"}, TOKEN)
        expect("STOP is answered without the model", (json.loads(answer)["reply"][:8], status()["stopped"]), ("Stopped.", ["carol"]))
        time.sleep(3)
        expect("and it was sent once only", len(texts), 1)
    finally:
        engine.terminate()
        engine.wait(10)
    print("PASSED")


if __name__ == "__main__":
    main(sys.argv[1])
