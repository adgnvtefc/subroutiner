"""Outputs: where a pipeline's text goes.

To add one: write a class that is made with (its config, the pipeline's name, the book) and
has send(self, text, event), and add it to OUTPUTS.
"""
import json
import os
import urllib.error
import urllib.request
from datetime import timedelta

# textbot's notify service: the only way a text leaves. (NOTIFY_URL points tests at a fake one.)
NOTIFY = os.environ.get("NOTIFY_URL", "http://127.0.0.1:8765/notify")
MAX_TEXT = 300                            # notify's limit per text
WAIT = timedelta(seconds=300)             # notify sends a person one text per 5 minutes
SENT = 200
DOWN = "down"              # notify isn't running: nothing was sent
# What notify's answer means for a text. The rule: a text that MAY have gone out is never sent again.
LATER = (429, DOWN)        # sent this person something too recently, or notify isn't running: certainly not sent, so it waits
BAD_TOKEN = 401            # textbot doesn't know the engine's token: certainly not sent, and so is everything else until that's fixed
GONE = {400: "refused", 404: "unknown contact"}    # certainly not sent, and never will be: dropped, and noted
UNKNOWN = "unknown"        # anything else (Messages failed or timed out, no answer in time): it may have gone out, so it's dropped, and noted


class Print:
    """{"type": "print"}: prints the text. For trying pipelines out."""

    def __init__(self, config, name, book):
        pass

    def send(self, text, event):
        print(text, flush=True)


class Reply:
    """{"type": "reply"}: answers whoever sent the message that started the pipeline, at once."""

    def __init__(self, config, name, book):
        pass

    def send(self, text, event):
        if event.reply is None:
            raise ValueError("nothing to reply to: this pipeline wasn't started by a message")
        event.reply(text)


class Textbot:
    """{"type": "textbot", "to": "me"}: texts that person through textbot. `to` is a name listed
    under "subroutiner" in textbot's contacts.json. The text goes into the outbox, and deliver()
    sends it, so nothing is lost if textbot is down or the person was just texted."""

    def __init__(self, config, name, book):
        self.to, self.name, self.book = config["to"], name, book

    def send(self, text, event):
        if len(text) > MAX_TEXT:
            text = text[:MAX_TEXT - 1].rstrip() + "…"
        self.book.queue(self.to, text, self.name, event.at.isoformat(timespec="minutes"))


OUTPUTS = {"print": Print, "reply": Reply, "textbot": Textbot}
# Each output in plain words, for the engine's page.
ABOUT = {"textbot": "Texts a person's phone, through textbot. At most one text per person every 5 minutes.",
         "reply": "Answers the message that started it.",
         "print": "Writes it in the engine's log. No text is sent. For trying things out."}


def notifier(token, url=NOTIFY):
    """The real send. Returns post(to, text), which gives notify's HTTP status, DOWN if notify
    isn't running, or None if it's unclear what happened (no answer in time)."""
    def post(to, text):
        request = urllib.request.Request(url, data=json.dumps({"to": to, "text": text}).encode(),
                                         headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(request, timeout=45) as response:   # notify itself waits up to 30 s on Messages
                return response.status
        except urllib.error.HTTPError as e:
            return e.code
        except urllib.error.URLError as e:
            return DOWN if isinstance(e.reason, ConnectionRefusedError) else None
        except OSError:
            return None
    return post


def deliver(book, post, now):
    """Send what can go now: at most one text per person, oldest first. The engine calls this every minute."""
    stamp = now.isoformat(timespec="minutes")
    for item in book.ready(now):
        # "sending" is written before the send. If the engine stops between here and the result,
        # the text is counted as possibly sent when it starts again, so it can never go out twice.
        book.mark(item, "sending")
        try:
            status = post(item["to"], item["text"])
        except Exception:      # whatever went wrong, it's unclear whether the text left
            status = None
        if status == SENT:
            book.finish(item, "sent", stamp)
            book.waits[item["to"]] = now + WAIT
            book.trouble = None
        elif status in LATER:
            book.mark(item, "queued")
        elif status == BAD_TOKEN:
            book.mark(item, "queued")
            book.trouble = "textbot refuses the engine's token"
        else:
            book.finish(item, GONE.get(status, UNKNOWN), stamp)
