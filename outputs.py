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
RETRY = (429, 502, None)   # sent too recently, Messages failed, notify not answering: keep it and try again
FAILED = {400: "refused", 401: "bad token", 404: "unknown contact"}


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


def notifier(token, url=NOTIFY):
    """The real send. Returns post(to, text), which gives notify's HTTP status, or None if notify isn't answering."""
    def post(to, text):
        request = urllib.request.Request(url, data=json.dumps({"to": to, "text": text}).encode(),
                                         headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(request, timeout=45) as response:   # notify itself waits up to 30 s on Messages
                return response.status
        except urllib.error.HTTPError as e:
            return e.code
        except OSError:
            return None
    return post


def deliver(book, post, now):
    """Send what can go now: at most one text per person, oldest first. The engine calls this every minute."""
    stamp = now.isoformat(timespec="minutes")
    for item in book.ready(now):
        # "sending" is written before the send. If the engine stops between here and the result,
        # the text is counted as sent when it starts again, so it can never go out twice.
        book.mark(item, "sending")
        status = post(item["to"], item["text"])
        if status == SENT:
            book.finish(item, "sent", stamp)
            book.waits[item["to"]] = now + WAIT
        elif status in RETRY:
            book.mark(item, "queued")
        else:
            book.finish(item, FAILED.get(status, f"refused ({status})"), stamp)
