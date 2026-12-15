"""Makes one person's account for the engine's page, or replaces it (to change a password).

    python3 account.py NAME      NAME is what textbot calls the person, under "chat" in its contacts.json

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


def make(name, textbot=TEXTBOT, accounts=None, ask=getpass.getpass):
    """Ask for the password twice and make the account. Raises ValueError, in words, if it can't."""
    name = name.strip().lower()
    chat = json.loads((textbot / "contacts.json").read_text()).get("chat", {})
    if name not in chat:
        raise ValueError(f'{name!r} isn\'t under "chat" in {textbot / "contacts.json"}')
    password = ask(f"A password for {name} (it won't show): ")
    if ask("The same password again: ") != password:
        raise ValueError("those two didn't match, so nothing was changed")
    (accounts or Accounts(HOME / "accounts.json")).add(name, chat[name], password)
    return f"{name} can now sign in with their phone number and that password"


if __name__ == "__main__":
    names = sys.argv[1:]
    if len(names) != 1:
        sys.exit(__doc__)
    try:
        print(make(names[0]))
    except (OSError, ValueError) as e:
        sys.exit(str(e))
