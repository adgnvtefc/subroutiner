"""Triggers: what starts a pipeline.

- "message" matches an event as it arrives.
- "once" and "daily" are due at a time. The engine keeps each pipeline's next time and starts it
  when the clock reaches it (engine.py says what happens when that's late).
"""
from datetime import datetime, timedelta

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]   # in datetime.weekday() order
WEEKDAYS = DAYS[:5]
TIMED = ("once", "daily")
REPEATING = ("daily",)
# Each trigger in plain words, for the engine's page.
ABOUT = {"once": "One time, at a date and time you give.",
         "daily": "Every day at a time you give, or only on the days of the week you pick.",
         "message": "Whenever a message arrives, by text or typed into the engine."}


def message(config, event):
    """{"type": "message", "source": "cli", "contains": "hi", "from": ["me"]}: a message from that
    input. "contains" (ignores case) and "from" (who sent it) are optional."""
    senders = config.get("from")
    return (event.source == config["source"]
            and config.get("contains", "").lower() in event.text.lower()
            and (senders is None or event.sender in senders))


def next_time(config, after):
    """When a time trigger is next due after `after`, or None if it never is again.

    {"type": "once", "at": "2026-12-15T22:00"}: that minute, one time.
    {"type": "daily", "at": "08:00"}: every day at that time. With "days": ["mon", "fri"], only those days.
    """
    if config["type"] == "once":
        at = datetime.fromisoformat(config["at"])
        return at if at > after else None
    if config["type"] == "daily":
        hour, minute = (int(part) for part in config["at"].split(":"))
        day = after.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if day <= after:
            day += timedelta(days=1)
        while DAYS[day.weekday()] not in (config.get("days") or DAYS):
            day += timedelta(days=1)
        return day
    return None


def check(config):
    """Raise ValueError if a trigger's settings can't work. Called when a pipeline is loaded or made."""
    kind = config.get("type")
    if kind == "message":
        if not config.get("source"):
            raise ValueError("a message trigger needs a source")
    elif kind == "once":
        datetime.fromisoformat(str(config.get("at")))      # raises ValueError itself if it isn't a date and time
    elif kind == "daily":
        datetime.strptime(str(config.get("at")), "%H:%M")  # the same, for a time of day
        if config.get("days") is not None and (not config["days"] or set(config["days"]) - set(DAYS)):
            raise ValueError(f"days must be some of {DAYS}")
    else:
        raise ValueError(f"unknown trigger type {kind!r}")


def clock_time(at):
    return at.strftime("%-I:%M %p")     # 8:00 AM


def describe(config):
    """A trigger in plain words: "every day at 8:00 AM", "on Tue Dec 15 at 10:00 PM"."""
    if config["type"] == "once":
        at = datetime.fromisoformat(config["at"])
        year = "" if at.year == datetime.now().year else f", {at.year}"     # said only when it isn't this year
        return f"on {at.strftime('%a %b')} {at.day}{year} at {clock_time(at)}"
    if config["type"] == "daily":
        days = [d for d in DAYS if d in (config.get("days") or DAYS)]
        which = "day" if days == DAYS else "weekday" if days == WEEKDAYS else ", ".join(d.capitalize() for d in days)
        return f"every {which} at {clock_time(datetime.strptime(config['at'], '%H:%M'))}"
    return f"when a message arrives from {config['source']}"
