"""A text comes in. This decides where it goes, and nothing else:

    1. STOP or START             handled right here, with no model
    2. the bot's last message is waiting for an answer ("reply yes to set it", or a question)
                                 -> straight back to that reminder's session. If the agent there
                                    says the text isn't about its reminder, the text goes on to step 3
    3. otherwise one model call sorts it into a fixed answer:
         none      ordinary chat: the engine passes, and the chatbot answers as usual
         list      the engine lists their reminders itself
         new       -> a new session in their symphony
         change N  -> reminder N's own session

In a session, the agent talks with the person and uses its tools (engine.py: Engine.tool).
What the person is told about a reminder is written here from what the book holds, never by
the model, so it always matches what will really be sent.

Every answer comes with a note: a category from the fixed list below, plus the reminder and
session it was about. Whoever delivers the answer (textbot) keeps the note beside its copy of
the conversation and hands the latest ones back with the next text; that is how step 2 knows.
"""
import re
import sys

import reminder

WAITING = ("proposed", "asked")    # the bot's last message asked this person something
# Every category a note can have:
#   chat       not about reminders; the chatbot answered
#   listed     they asked what they have
#   proposed   a draft was shown, waiting for yes        asked     the agent asked them a question
#   said       the agent told them something that needs no answer ("reminders can't do that yet")
#   confirmed  a reminder was set or changed             cancelled
#   stopped / started                                    delivered (a reminder going out: engine.py)
PASS = {"reply": None, "note": {"category": "chat"}}
SORT = """You sort one text message that a person sent to a texting assistant. The assistant can keep \
reminders: texts it sends the person at times they choose. Answer with exactly one of these and nothing else:

none       ordinary conversation, or a request for anything not listed below
list       they want to see the reminders they have
new        they want a new reminder or scheduled text
change N   they want to change or cancel reminder number N (a number from their list)"""
ANSWER = re.compile(r"(none|list|new|change #?(\d+))")


def handle(engine, person, text, recent):
    """What to do with one text from `person`. `recent` is the notes on the latest messages of
    their conversation, oldest first (may be empty). Returns {"reply", "note"}; a reply of None
    means the engine passes, and the chatbot should answer."""
    word = text.strip().upper()
    if word in ("STOP", "START"):
        engine.stop(person, word == "STOP")
        reply = ("Stopped. Nothing will be sent to you until you text START." if word == "STOP"
                 else "Started again. Your reminders will be sent as before.")
        return {"reply": reply, "note": {"category": "stopped" if word == "STOP" else "started"}}
    last = recent[-1] if recent else {}
    waiting = last.get("session") if last.get("category") in WAITING else None
    if waiting:
        answer = converse(engine, person, text, waiting)
        if answer:     # None: the agent there said this text isn't about its reminder, so it's sorted like any other
            return answer
    mine = [r for r in engine.book.of(person) if engine.state(r) in ("set", "not set yet")]
    answer = sort(engine, text, mine, last)
    if answer == "list":
        return {"reply": listing(engine, mine), "note": {"category": "listed"}}
    if answer == "new":
        return converse(engine, person, text, None) or PASS
    if answer.startswith("change"):
        chosen = next((r for r in mine if r["id"] == int(ANSWER.fullmatch(answer).group(2))), None)
        if chosen and chosen["session"] is None:     # made on the page: its first conversation starts now
            return converse(engine, person, text, None, adopt=chosen) or PASS
        if chosen and chosen["session"] != waiting:
            return converse(engine, person, text, chosen["session"]) or PASS
    return PASS


def sort(engine, text, mine, last):
    """The model's fixed answer for this text: "none", "list", "new" or "change N". Anything
    else it says, or any failure, counts as "none": the chatbot answers."""
    lines = [f"#{r['id']}: " + "; ".join(reminder.describe(e) for e in r["entries"] or r["draft"] or []) for r in mine]
    about = f"\nThe last text they got from the assistant was about reminder #{last['reminder']}." if last.get("reminder") else ""
    question = f"Their reminders:\n{chr(10).join(lines) or '(none)'}{about}\n\nThe message:\n{text}"
    try:
        said = engine.orchestra.ask([{"role": "system", "content": SORT}, {"role": "user", "content": question}])
    except Exception as e:
        return engine.failed("sorting a text", e) or "none"
    found = ANSWER.fullmatch(said.strip().lower())
    return found.group(1) if found else "none"


def listing(engine, mine):
    if not mine:
        return "You have no reminders. To set one, text me what to send you and when."
    return "\n".join(["Your reminders:", *(engine.words(r) for r in mine), "To change or cancel one, text me what to change."])


def converse(engine, person, text, session, adopt=None):
    """Give the text to the agent, in the reminder's session (None: a new one), then answer from
    what the agent did. Returns None when the agent says the text isn't about its reminder.
    The agent sees the time with every message, since "tomorrow" needs it.
    `adopt`: a reminder made on the page, with no session yet. The new session becomes its own,
    and its first message says which reminder it is."""
    about = f" [This conversation is about a reminder they made on a web page. It is now set as {engine.words(adopt)}]" if adopt else ""
    message = f"[It is {engine.now():%A %Y-%m-%d %H:%M}]{about} {text}"
    if adopt:
        engine.adopting[person] = adopt
    try:
        result = engine.orchestra.turn(person, session, message) if session else engine.orchestra.start(person, message)
    except Exception as e:
        engine.adopting.pop(person, None)
        return engine.failed("a turn with the agent", e) or PASS
    if adopt:
        with engine.book.lock:     # the agent may have used no tool: the session is still this reminder's
            engine.adopting.pop(person, None)
            if adopt["session"] is None:
                adopt["session"] = result["session"]
                engine.book.save()
    session, did = result["session"], engine.did(result["session"])
    mine = engine.book.by_session(session)
    note = {"category": "asked", "reminder": mine["id"] if mine else None, "session": session}
    if did == "set_reminder":
        engine.show(mine)
        return {"reply": f"Not set yet. {engine.words(mine, draft=True)}\nReply yes to set it, or tell me what to change.",
                "note": dict(note, category="proposed")}
    if did == "confirm_reminder":
        engine.note(mine, f"Reminder #{mine['id']} is now set. {engine.words(mine)}")
        return {"reply": f"Set. {engine.words(mine)}\nTo change or cancel it, just text me.", "note": dict(note, category="confirmed")}
    if did == "cancel_reminder":
        engine.note(mine, f"Reminder #{mine['id']} was cancelled.")
        return {"reply": f"Cancelled #{mine['id']}. Nothing more will be sent from it.", "note": dict(note, category="cancelled")}
    if did == "not_about_reminders":
        return None
    if result["outcome"] != "answered" or not result["answer"].strip():     # cut off, or out of steps: nothing usable
        print(f"the agent's turn ended as {result['outcome']}: passing", file=sys.stderr, flush=True)
        return PASS
    # The agent used no tool and said something. Only a question waits for the person's answer.
    words = result["answer"].strip()
    return {"reply": words, "note": dict(note, category="asked" if words.endswith("?") else "said")}
