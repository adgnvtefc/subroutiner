"""Links the engine to textbot, once per person, so they can make reminders by text and be sent them.

    python3 link_textbot.py NAME      NAME is what textbot calls the person, under "chat" in its contacts.json

It changes three files, and prints no number and no token:
- textbot's .env              gets NOTIFY_TOKEN_SUBROUTINER, a new random token (kept if already there)
- ~/.subroutiner/env          gets the same token, as TEXTBOT_TOKEN
- textbot's contacts.json     lists NAME under "subroutiner", with the number they have under "chat"
Running it again changes nothing that's already right. Afterwards restart textbot (notify and the
chatbot) and the engine: each reads these files when it starts.
"""
import json
import secrets
import sys
from pathlib import Path

import env

TEXTBOT = Path.home() / "projects" / "textbot"
HOME = Path.home() / ".subroutiner"


def set_line(path, key, value):
    """Make the env file say KEY=value, leaving its other lines alone."""
    lines = [line for line in (path.read_text().splitlines() if path.exists() else []) if not line.startswith(f"{key}=")]
    env.write(path, "\n".join([*lines, f"{key}={value}"]) + "\n")


def link(name, textbot=TEXTBOT, home=HOME):
    """Do the three changes. Returns what it did, in words. Raises ValueError if NAME isn't someone textbot chats with."""
    name = name.strip().lower()
    contacts = json.loads((textbot / "contacts.json").read_text())
    if name not in contacts.get("chat", {}):
        raise ValueError(f'{name!r} isn\'t under "chat" in {textbot / "contacts.json"}: only someone the chatbot answers can text it reminders')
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
        env.write(textbot / "contacts.json", json.dumps(contacts, indent=2) + "\n")
        did.append(f'listed {name} under "subroutiner" in textbot\'s contacts.json')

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
