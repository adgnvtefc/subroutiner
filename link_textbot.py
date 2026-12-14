"""Links the engine to textbot, once, so one person can make subroutines by text.

    python3 link_textbot.py NAME      NAME is what textbot calls the person, under "chat" in its contacts.json

It changes four files, and prints no number and no token:
- textbot's .env              gets NOTIFY_TOKEN_SUBROUTINER, a new random token (kept if already there)
- ~/.subroutiner/env          gets the same token, as TEXTBOT_TOKEN
- textbot's contacts.json     lists NAME under "subroutiner", with the number they have under "chat"
- ~/.subroutiner/pipelines.json   gets the "textbot" input, and a "by-text" pipeline NAME can use
Running it again changes nothing that's already right. Afterwards restart textbot (notify and the
chatbot) and the engine: each reads these files when it starts.
"""
import json
import os
import secrets
import sys
from pathlib import Path

import env

TEXTBOT = Path.home() / "projects" / "textbot"
HOME = Path.home() / ".subroutiner"


def write(path, text):
    """Replace a private file whole. Only this account can read it."""
    tmp = path.with_name(path.name + ".tmp")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write(text)
    os.replace(tmp, path)


def set_line(path, key, value):
    """Make the env file say KEY=value, leaving its other lines alone."""
    lines = [line for line in (path.read_text().splitlines() if path.exists() else []) if not line.startswith(f"{key}=")]
    write(path, "\n".join([*lines, f"{key}={value}"]) + "\n")


def link(name, textbot=TEXTBOT, home=HOME):
    """Do the four changes. Returns what it did, in words. Raises ValueError if NAME isn't someone textbot chats with."""
    name = name.strip().lower()
    contacts = json.loads((textbot / "contacts.json").read_text())
    if name not in contacts.get("chat", {}):
        raise ValueError(f'{name!r} isn\'t under "chat" in {textbot / "contacts.json"}: only someone the chatbot answers can text it subroutines')
    did = []

    token = env.load(textbot / ".env").get("NOTIFY_TOKEN_SUBROUTINER") or secrets.token_urlsafe(32)
    if env.load(textbot / ".env").get("NOTIFY_TOKEN_SUBROUTINER") != token:
        set_line(textbot / ".env", "NOTIFY_TOKEN_SUBROUTINER", token)
        did.append("made a token in textbot's .env")
    if env.load(home / "env").get("TEXTBOT_TOKEN") != token:
        set_line(home / "env", "TEXTBOT_TOKEN", token)
        did.append(f"copied the token to {home / 'env'}")

    if contacts.setdefault("subroutiner", {}).get(name) != contacts["chat"][name]:
        contacts["subroutiner"][name] = contacts["chat"][name]
        write(textbot / "contacts.json", json.dumps(contacts, indent=2) + "\n")
        did.append(f'listed {name} under "subroutiner" in textbot\'s contacts.json')

    path = home / "pipelines.json"
    config = json.loads(path.read_text())
    before = json.dumps(config)
    if "textbot" not in config["inputs"]:
        config["inputs"].append("textbot")
    by_text = next((p for p in config["pipelines"] if p["name"] == "by-text"), None)
    if by_text is None:
        by_text = {"name": "by-text", "trigger": {"type": "message", "source": "textbot", "from": []},
                   "process": {"type": "manage"}, "output": {"type": "reply"}}
        config["pipelines"].append(by_text)
    if name not in by_text["trigger"].setdefault("from", []):
        by_text["trigger"]["from"].append(name)
    if json.dumps(config) != before:
        write(path, json.dumps(config, indent=2) + "\n")
        did.append(f"let {name} make subroutines by text in {path}")
    return did or ["nothing to change: it was already linked"]


if __name__ == "__main__":
    names = sys.argv[1:]
    if len(names) != 1:
        sys.exit(__doc__)
    try:
        for line in link(names[0]):
            print(line)
    except (OSError, ValueError) as e:
        sys.exit(str(e))
    print("now restart textbot (notify and the chatbot) and the engine")
