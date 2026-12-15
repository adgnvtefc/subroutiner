"""Talk to the engine from the terminal, as if you had texted it: the same door textbot uses.

Usage: python3 say.py NAME          then type messages; an empty line or Ctrl-D ends it

NAME is whose reminders these are (the name textbot knows you by). Nothing here is texted to
anyone: replies are printed. Reminders you set this way are real, and are texted when due.
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

HOME = Path(os.environ.get("SUBROUTINER_HOME", Path.home() / ".subroutiner"))


def main(name):
    running = json.loads((HOME / "running.json").read_text())    # where the engine listens, and this run's token
    recent = []     # the notes on this conversation so far: what textbot keeps for a real one
    while True:
        try:
            text = input("> ").strip()
        except EOFError:
            break
        if not text:
            break
        body = {"from": name, "text": text, "recent": recent[-20:]}
        request = urllib.request.Request(running["url"] + "/message", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", "Authorization": f"Bearer {running['token']}"})
        with urllib.request.urlopen(request, timeout=120) as response:
            answer = json.load(response)
        recent.append(answer["note"])
        print(answer["reply"] or "(not about reminders: the chatbot would answer this)", f"   [{answer['note']['category']}]")


if __name__ == "__main__":
    main(sys.argv[1])
