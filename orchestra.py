"""Everything the engine asks of orchestra, over HTTP to its always-on gateway (port 8001).
Every model call and every agent goes through here; nothing else in the engine reaches a model.

Each person has a symphony in orchestra, named after them, and each reminder has one session
in it: the conversation that made it. orchestra runs those sessions; this file only asks.
textbot keeps the person's chat in the same symphony, as one more session (its chat.py).
"""
import json
import os
import urllib.request
from pathlib import Path
from urllib.parse import quote

import env

URL = os.environ.get("ORCHESTRA_URL", "http://127.0.0.1:8001")
KEY_FILE = Path(os.environ.get("ORCHESTRA_ENV", Path.home() / "projects" / "harness" / ".env"))
APP = os.environ.get("ORCHESTRA_APP", "subroutiner")     # the name orchestra files everything under (a rehearsal uses another)
AGENT = "reminders"                                   # agents/reminders.md, here in this folder
PROJECT = str(Path(__file__).resolve().parent)        # where orchestra finds agents/ and tools.py
MODEL = "Qwen3.8-27B-MLX-8bit"
SORT_SECONDS, TURN_SECONDS = 60, 100   # textbot waits 120 s for the engine, so the engine gives up first
# Said by whichever of subroutiner and textbot meets a person first; orchestra shows it to every session.
# textbot's chat.py says the same words.
CONDUCTOR = ("# {name}\nThis symphony is one person, {name}. Their chat with textbot is one session here, "
             "and each reminder subroutiner sends them is another.\n")


def post(path, body, seconds):
    key = os.environ.get("OMLX_API_KEY") or env.load(KEY_FILE).get("OMLX_API_KEY", "")
    request = urllib.request.Request(URL + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(request, timeout=seconds) as response:
        return json.load(response)


def ask(messages):
    """One plain model call, for sorting a text (incoming.py). Kept nowhere by orchestra: most
    texts it sees are ordinary chat, and those are nobody's to record. Returns the model's words.
    Raises if the reply was cut off: a cut-off reply can be the model's unfinished thinking."""
    choice = post(f"/{APP}/ephemeral/v1/chat/completions", {"model": MODEL, "messages": messages}, SORT_SECONDS)["choices"][0]
    if choice.get("finish_reason") == "length":
        raise ValueError("the model's reply was cut off")
    return choice["message"].get("content") or ""


def start(person, message):
    """A new session in the person's symphony (made now if this is their first), and its first
    turn. Returns {"session", "answer", "outcome"}."""
    post(f"/{APP}/symphonies", {"name": person, "agents": [AGENT], "conductor": CONDUCTOR.format(name=person)}, SORT_SECONDS)
    return post(f"/{APP}/symphonies/{quote(person, safe='')}/sessions", {"agent": AGENT, "project": PROJECT, "message": message}, TURN_SECONDS)


def turn(person, session, message):
    """One more turn of a reminder's session. Returns {"session", "answer", "outcome"}."""
    return post(f"/{APP}/symphonies/{quote(person, safe='')}/sessions/{session}/turns", {"message": message}, TURN_SECONDS)


def note(person, session, text):
    """Add a line to a reminder's session without running the model: what was sent, what changed."""
    post(f"/{APP}/symphonies/{quote(person, safe='')}/sessions/{session}/notes", {"text": text}, SORT_SECONDS)
