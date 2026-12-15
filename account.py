"""Makes one person's account for the engine's page, or replaces it (to change a password).

    python3 account.py NAME               NAME is what textbot calls the person, under "chat" in its contacts.json
    python3 account.py NAME --operator    ...and they also see the pipelines that belong to no one

They sign in with their phone number and a password. The number is read from textbot's
contacts.json and is never printed. The password is typed here, at a prompt that doesn't show
it, so it's never in a file, a command line or the shell's history. Only its slow hash is kept,
in ~/.subroutiner/accounts.json. The engine doesn't need a restart.
"""
import getpass
import json
import sys
from pathlib import Path

from accounts import Accounts

TEXTBOT = Path.home() / "projects" / "textbot"
HOME = Path.home() / ".subroutiner"


def make(name, operator=False, textbot=TEXTBOT, accounts=None, ask=getpass.getpass):
    """Ask for the password twice and make the account. Raises ValueError, in words, if it can't."""
    name = name.strip().lower()
    chat = json.loads((textbot / "contacts.json").read_text()).get("chat", {})
    if name not in chat:
        raise ValueError(f'{name!r} isn\'t under "chat" in {textbot / "contacts.json"}')
    password = ask(f"A password for {name} (it won't show): ")
    if ask("The same password again: ") != password:
        raise ValueError("those two didn't match, so nothing was changed")
    (accounts or Accounts(HOME / "accounts.json")).add(name, chat[name], password, operator)
    return f"{name} can now sign in with their phone number and that password"


if __name__ == "__main__":
    arguments = [a for a in sys.argv[1:] if a != "--operator"]
    if len(arguments) != 1:
        sys.exit(__doc__)
    try:
        print(make(arguments[0], operator="--operator" in sys.argv))
    except (OSError, ValueError) as e:
        sys.exit(str(e))
