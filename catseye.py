"""Tells catseye (the analytics collector on this Mac) that something happened.

Only that it happened and what kind it was: never who, never a label, never the words of a text.
catseye being slow or down changes nothing here: each report goes out on its own thread, and a
failure is dropped.
"""
import json
import os
import threading
import urllib.request

URL = os.environ.get("CATSEYE_URL", "http://127.0.0.1:8790/v1/e")     # set it to nothing to turn reporting off
SITE = "subroutiner"


def reporter(url=URL):
    """report(name, data) for the engine to call, e.g. report("subroutine_made", {"when": "once"})."""
    def report(name, data):
        if not url:
            return
        body = json.dumps({"site": SITE, "name": name, "data": data}).encode()

        def post():
            try:
                urllib.request.urlopen(urllib.request.Request(url, data=body), timeout=5).read()
            except Exception:      # analytics must never be able to break the engine
                pass

        threading.Thread(target=post, daemon=True).start()
    return report
