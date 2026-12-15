"""The reminders agent's four tools, as orchestra sees them. orchestra loads this file and runs
it inside its own process (not the engine's), so it does no work itself: each tool passes the
call to the engine, which checks it and changes the book (engine.py: Engine.tool).

A call says which session and whose symphony it came from. Those come from orchestra, not from
the model, so the model can't act on another person's reminder.
"""
import json
import os
import urllib.request
from pathlib import Path

from orchestra.tools import Tool

HOME = Path(os.environ.get("SUBROUTINER_HOME", Path.home() / ".subroutiner"))
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def engine(context, tool, arguments):
    """Pass one tool call to the running engine, and return what it says back."""
    running = json.loads((HOME / "running.json").read_text())     # where the engine listens, and this run's token
    body = {"session": context.session, "person": context.symphony, "tool": tool, "arguments": arguments}
    request = urllib.request.Request(running["url"] + "/tool", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {running['token']}"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)["result"]


def set_reminder(context, entries):
    return engine(context, "set_reminder", {"entries": entries})


def confirm_reminder(context):
    return engine(context, "confirm_reminder", {})


def cancel_reminder(context):
    return engine(context, "cancel_reminder", {})


def not_about_reminders(context):
    return engine(context, "not_about_reminders", {})


def schema(name, description, properties=None, required=()):
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties or {}, "required": list(required)}}}


ENTRY = {"type": "object", "required": ["text", "time"], "properties": {
    "text": {"type": "string", "description": "The words to send, as the person gave them."},
    "time": {"type": "string", "description": 'When, on a 24-hour clock: "07:00", "22:30".'},
    "days": {"type": "array", "items": {"type": "string", "enum": DAYS},
             "description": "For a text that repeats: the days of the week it is sent on. Every day is all seven."},
    "date": {"type": "string", "description": 'For a text sent once: the date, "YYYY-MM-DD". Use days or date, never both.'}}}

TOOLS = [
    Tool(set_reminder, schema("set_reminder", "Write or rewrite this reminder as a draft. The person is then shown it and asked to say yes.",
                              {"entries": {"type": "array", "items": ENTRY, "description": "Every text this reminder sends, and when."}},
                              ["entries"]), "allow"),
    Tool(confirm_reminder, schema("confirm_reminder", "The person said yes to the draft they were shown: set it."), "allow"),
    Tool(cancel_reminder, schema("cancel_reminder", "Cancel this reminder: nothing more is sent from it."), "allow"),
    Tool(not_about_reminders, schema("not_about_reminders", "The person's newest message isn't about this reminder: hand it to the ordinary chatbot."), "allow"),
]
