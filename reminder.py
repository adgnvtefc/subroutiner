"""A reminder: the one kind of subroutine there is for now. It texts its owner fixed words at
set times. A reminder is a list of entries, so one reminder can send different texts at
different times on different days:

    {"text": "gym", "time": "07:00", "days": ["mon", "wed", "fri"]}       every Mon, Wed and Fri at 7:00 AM
    {"text": "call the dentist", "time": "15:30", "date": "2026-12-17"}   once, on that day

Everything about an entry is here: checking one the agent wrote, working out when it is due,
and saying it in words. Times are this Mac's local time.
"""
from datetime import date, datetime, time, timedelta

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
MAX_ENTRIES = 10
MAX_TEXT = 300     # the longest text textbot sends

def check(entries, now):
    """The entries as the engine keeps them. ValueError, in words the agent can act on, if
    anything about them is wrong: this is the only way an entry gets in."""
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_ENTRIES:
        raise ValueError(f"entries must be a list of 1 to {MAX_ENTRIES} entries")
    return [_checked(entry, now) for entry in entries]


def _checked(entry, now):
    if not isinstance(entry, dict):
        raise ValueError("each entry must be an object with text, time, and days or date")
    text = " ".join(str(entry.get("text") or "").split())
    if not 0 < len(text) <= MAX_TEXT:
        raise ValueError(f"text must be 1 to {MAX_TEXT} characters")
    try:
        at = datetime.strptime(str(entry.get("time")), "%H:%M").time()
    except ValueError:
        raise ValueError(f'time must be 24-hour "HH:MM" such as "07:00" or "22:30", not {entry.get("time")!r}') from None
    clean = {"text": text, "time": at.strftime("%H:%M")}
    days, day = entry.get("days"), entry.get("date")
    if bool(days) == bool(day):
        raise ValueError('each entry needs "days" (it repeats) or "date" (it happens once), and not both')
    if days:
        if not isinstance(days, list) or any(name not in DAYS for name in days):
            raise ValueError(f"days must be a list of names from {DAYS}")
        clean["days"] = [name for name in DAYS if name in days]
    else:
        try:
            on = date.fromisoformat(str(day))
        except ValueError:
            raise ValueError(f'date must be "YYYY-MM-DD", not {day!r}') from None
        if datetime.combine(on, at) <= now:
            raise ValueError(f"{on} at {clean['time']} has already passed (it is now {now:%Y-%m-%d %H:%M})")
        clean["date"] = on.isoformat()
    return clean


def times(entry, now):
    """(the latest time at or before `now` the entry is for, the first one after `now`).
    Either is None when there's no such time: an entry for one date has only that one."""
    at = time.fromisoformat(entry["time"])
    if "date" in entry:
        when = datetime.combine(date.fromisoformat(entry["date"]), at)
        return (when, None) if when <= now else (None, when)
    near = [datetime.combine(now.date() + timedelta(days=offset), at) for offset in range(-7, 8)]
    near = [when for when in near if DAYS[when.weekday()] in entry["days"]]
    return (max((when for when in near if when <= now), default=None),
            min((when for when in near if when > now), default=None))


def clock(when):
    """A time of day the way people write it: "7:00 AM"."""
    return when.strftime("%I:%M %p").lstrip("0")


def day(when):
    """A date the way people write it: "Thu Dec 17"."""
    return f"{when:%a %b} {when.day}"


def describe(entry):
    """One entry in words: "gym" every Mon, Wed and Fri at 7:00 AM."""
    if "date" in entry:
        when = "on " + day(date.fromisoformat(entry["date"]))
    elif entry["days"] == DAYS:
        when = "every day"
    elif entry["days"] == DAYS[:5]:
        when = "every weekday"
    else:
        names = [name.capitalize() for name in entry["days"]]
        when = "every " + (names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1])
    return f'"{entry["text"]}" {when} at {clock(time.fromisoformat(entry["time"]))}'


# The template, described like a technical document: what sets one up, what starts it, what it
# takes, what it does. The page draws it; "sentence" is the fill-in-the-blank line, and each
# blank is one of the parameters, filled with that parameter's "picker": "time" (hour, minute and
# AM/PM), "days" (a button per day, or one date) or "text" (a box to type in, starting from
# "example"). "say" is how the choices are written in a text to the bot, as in
# "every weekday at 7 am text me: stretch".
TEMPLATE = {
    "id": "text-reminder",     # its address on the page: #templates/text-reminder
    "name": "Text reminder",
    "what": "Texts you words you choose, at times you choose. One reminder can hold several "
            "at once: different words at different times on different days.",
    "sentence": ["At ", {"blank": "time"}, " on ", {"blank": "days"}, ", send ", {"blank": "message"},
                 " to my phone."],
    "say": "{days} at {time} text me: {message}",
    "set_up": [{"where": "A text to the bot",
                "how": "Say what to send and when, in your own words. The bot shows you the reminder "
                       "and sets it only after you say yes."},
               {"where": "This page", "how": "Fill in the sentence and press Create. It's set at once."}],
    "inputs": [{"name": "The clock", "what": "Starts it at each time you set, in this Mac's time zone."}],
    "parameters": [
        {"name": "time", "what": "When it sends, to the minute.", "values": "Any time of day.", "picker": "time"},
        {"name": "days", "what": "Which days it repeats on, or one date for a single text.",
         "values": "Any days of the week, or one date.", "picker": "days"},
        {"name": "message", "what": "The words it sends, as you wrote them.",
         "values": f"1 to {MAX_TEXT} characters.", "picker": "text", "example": "stretch", "max": MAX_TEXT},
    ],
    "limits": f"Up to {MAX_ENTRIES} time, days and message sets in one reminder.",
    "outputs": [{"name": "A text to your phone", "what": "Sent through textbot to the number you sign in with. "
                                                       "If it's over an hour late (the Mac was off), it's skipped."}],
    "manage": [["what reminders do I have?", "Lists them, with their numbers."],
               ["change #2 to 8 am / cancel #2", "Changes or cancels one. You see the change and say yes."],
               ["STOP", "Nothing more is sent to you until you text START."]],
}
