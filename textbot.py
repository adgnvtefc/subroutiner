"""Sending a text. The only way one leaves is textbot's notify service (port 8765), which knows
the phone numbers; the engine only ever names a person.

What matters about a send is whether the text MAY have gone out, because a text that may have
gone out is never sent again:

    "sent"     it went
    "later"    certainly not sent, and worth trying again in a minute (textbot is down, or it
               texted this person within the last 5 minutes)
    "refused"  certainly not sent, and trying again won't help (textbot doesn't know the engine's
               token, or doesn't list this person for it)
    "unsure"   anything else: Messages failed or nobody answered in time. It may have gone out.
"""
import json
import os
import urllib.error
import urllib.request

NOTIFY = os.environ.get("NOTIFY_URL", "http://127.0.0.1:8765/notify")
RESULTS = {200: "sent", 429: "later", 400: "refused", 401: "refused", 404: "refused"}


def sender(token, url=NOTIFY):
    """Returns send(to, text, note). `note` goes with the text so textbot can mark it in its own
    notes on the conversation ("this was reminder #3 going out"); the person never sees it."""
    def send(to, text, note):
        request = urllib.request.Request(url, data=json.dumps({"to": to, "text": text, "note": note}).encode(),
                                         headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(request, timeout=45) as response:    # notify itself waits up to 30 s on Messages
                return RESULTS.get(response.status, "unsure")
        except urllib.error.HTTPError as e:
            return RESULTS.get(e.code, "unsure")
        except urllib.error.URLError as e:
            return "later" if isinstance(e.reason, ConnectionRefusedError) else "unsure"
        except OSError:
            return "unsure"
    return send
