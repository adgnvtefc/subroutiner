"""The "manage" process: a person makes, lists and cancels subroutines by text.

    {"type": "manage"}

One model call reads the text. The model either picks a tool (schedule, cancel or show) or says
the text isn't about any of that; then this process says nothing, and textbot answers the text
as ordinary chat. The model only chooses the tool and fills in its arguments. Everything it
asks for is checked here before anything is made, and the reply is written here, not by the model.
"""
import sys
from datetime import date, datetime, timedelta

import orchestra
import triggers

MOST = 20         # subroutines one person can have at a time
LABEL = 60        # characters of a subroutine's label
AHEAD = 8         # how many coming days the model is shown, so it needn't work out dates itself
UNREADABLE = "Something went wrong reading that, so nothing was changed. Try saying it another way."

SYSTEM = """You sort one text message that a person sent to their assistant. Decide whether it asks for one of these:
- to be reminded of something, or texted something, later (once or on a schedule): call schedule
- to cancel or stop one of their scheduled texts listed below: call cancel with its number
- to see their scheduled texts: call show
If it asks for none of these, answer with the single word: no. Never answer the message itself.
A request for a new scheduled text gets a schedule call even if it looks like one they already have.

Now: {now}.
The coming days: {days}.
Their scheduled texts:
{mine}"""

# What a person can ask for by text, in plain words, for the engine's page. Each is one schedule() call below.
KINDS = [
    {"title": "A reminder", "example": "remind me at 10 pm tomorrow to buy groceries",
     "what": "One text, at the time you pick. It says exactly what you asked for, then it's finished."},
    {"title": "A repeating text", "example": "text me every weekday at 7 am: take your vitamins",
     "what": "The same words every day, or only on the days you pick, until you cancel it."},
    {"title": "A text written fresh each time", "example": "text me every morning at 8 am the weather forecast for new york city",
     "what": "The model writes it at the moment it's due, so it can carry new information. "
             "Right now the only thing it can look up is the weather. It can be one-time or repeating."},
]
COMMANDS = [
    {"text": "what do i have scheduled", "does": "Lists yours, each with its number."},
    {"text": "cancel #2", "does": "Removes that one. Describing it works too: \"cancel the weather one\"."},
    {"text": "STOP", "does": "Holds every text to you. Nothing is lost."},
    {"text": "START", "does": "Sends what was held and carries on."},
]

TOOLS = [
    {"type": "function", "function": {
        "name": "schedule",
        "description": "Set up a text message to be sent later, once or on a repeating schedule.",
        "parameters": {"type": "object", "required": ["repeat", "time", "label"], "properties": {
            "repeat": {"type": "string", "enum": ["once", "daily", "weekly"]},
            "date": {"type": "string", "description": "For once: the day, as YYYY-MM-DD."},
            "time": {"type": "string", "description": "The time of day, 24-hour, as HH:MM."},
            "days": {"type": "array", "items": {"type": "string", "enum": triggers.DAYS},
                     "description": "For weekly: which days of the week."},
            "say": {"type": "string", "description": "The exact words to send, when the message is the same every "
                                                     "time, like 'Reminder: buy groceries'. Give say or write, not both."},
            "write": {"type": "string", "description": "What to write fresh each time, when the message needs new "
                                                       "information, like 'the weather forecast for New York City'."},
            "label": {"type": "string", "description": "A few words that name it, like 'buy groceries'."}}}}},
    {"type": "function", "function": {
        "name": "cancel", "description": "Remove one of the person's scheduled texts.",
        "parameters": {"type": "object", "required": ["id"], "properties": {"id": {"type": "integer"}}}}},
    {"type": "function", "function": {
        "name": "show", "description": "List the person's scheduled texts.",
        "parameters": {"type": "object", "properties": {}}}},
]


def manage(config, event, engine):
    now, mine = engine.now(), engine.book.mine(event.sender)
    system = SYSTEM.format(
        now=now.strftime("%A %Y-%m-%d %H:%M"),
        days=", ".join((now + timedelta(days=i)).strftime("%a %Y-%m-%d") for i in range(AHEAD)),
        mine="\n".join(line(sub) for sub in mine) or "none")
    message = engine.chat([{"role": "system", "content": system}, {"role": "user", "content": event.text}],
                          tools=TOOLS, note={"for": "manage"})
    replies = []
    for _, name, arguments in orchestra.calls(message):
        if name not in ACTIONS:
            continue
        try:
            if arguments is None:
                raise ValueError("the model's request couldn't be read")
            replies.append(ACTIONS[name](arguments, event, engine))
        except Exception as e:     # one request going wrong mustn't lose the reply to another
            print(f"manage: {name} failed: {e!r}", file=sys.stderr, flush=True)
            replies.append(UNREADABLE)
    return "\n".join(replies) or None


def line(sub):
    return f'#{sub["id"]} {sub["label"]}: {triggers.describe(sub["trigger"])}'


def listing(event, engine):
    mine = engine.book.mine(event.sender)
    if not mine:
        return "You have no subroutines."
    stopped = "\nThey're stopped. Text START to get them again." if event.sender in engine.book.stopped else ""
    return "Your subroutines:\n" + "\n".join(line(sub) for sub in mine) + stopped


def when(arguments, now):
    """The trigger the model asked for. Raises ValueError, in words for the person, if it can't work."""
    try:
        clock = datetime.strptime(str(arguments.get("time")), "%H:%M").time()
    except ValueError:
        raise ValueError("I need a time, like 9 pm.") from None
    repeat = arguments.get("repeat")
    if repeat == "once":
        try:
            day = date.fromisoformat(arguments["date"]) if arguments.get("date") else None
        except (ValueError, TypeError):
            raise ValueError("I couldn't tell which day you meant.") from None
        at = datetime.combine(day or now.date(), clock)
        if day is None and at <= now:
            at += timedelta(days=1)      # "at 10 pm", said after 10 pm, means tomorrow
        if at <= now:
            raise ValueError("that time has already passed.")
        return {"type": "once", "at": at.isoformat(timespec="minutes")}
    asked = arguments.get("days") if isinstance(arguments.get("days"), list) else []
    days = [day for day in triggers.DAYS if day in asked]
    if repeat == "daily" and not days:
        return {"type": "daily", "at": f"{clock:%H:%M}"}
    if repeat in ("daily", "weekly"):      # "daily" with days is a model's way of saying "every weekday"
        if not days:
            raise ValueError("I need to know which days.")
        return {"type": "daily", "at": f"{clock:%H:%M}", "days": days}
    raise ValueError("I couldn't tell when you want it.")


def what(arguments):
    """The process the model asked for, and a label. Fresh writing wins if it gave both."""
    say, write = (str(arguments.get(key) or "").strip() for key in ("say", "write"))
    if write:
        process = {"type": "ask", "prompt": write}
    elif say:
        process = {"type": "template", "text": say.replace("{", "{{").replace("}", "}}")}   # braces are the template's own marks
    else:
        raise ValueError("I couldn't tell what to send.")
    return process, (str(arguments.get("label") or "").strip() or say or write)[:LABEL]


def schedule(arguments, event, engine):
    try:
        trigger = when(arguments, engine.now())
        process, label = what(arguments)
    except ValueError as e:
        return f"I couldn't set that up: {e}"
    # Made by text, it texts back the person who asked. Made from the command line, it prints.
    output = {"type": "textbot", "to": event.sender} if event.source == "textbot" else {"type": "print"}
    with engine.book.lock:      # counted and added in one go, so two texts at once can't both slip under the limit
        if len(engine.book.mine(event.sender)) >= MOST:
            return f"I couldn't set that up: you already have {MOST}. Cancel one first."
        sub = engine.make(event.sender, label, {"trigger": trigger, "process": process, "output": output})
    return f'Set #{sub["id"]}: "{label}", {triggers.describe(trigger)}. To remove it, text: cancel #{sub["id"]}'


def cancel(arguments, event, engine):
    try:
        number = int(str(arguments.get("id")).lstrip("#"))     # models send 2, "2" and "#2"
    except ValueError:
        return "I couldn't tell which one to cancel. " + listing(event, engine)
    sub = engine.cancel(event.sender, number)
    if not sub:
        return f"You have no #{number}. " + listing(event, engine)
    return f'Cancelled #{sub["id"]}: "{sub["label"]}".'


def show(arguments, event, engine):
    return listing(event, engine)


ACTIONS = {"schedule": schedule, "cancel": cancel, "show": show}
