"""Accounts: who can sign in to the engine's page, and see their own reminders there.

An account is a person textbot knows, their phone number, and a slow hash of their password.
They're kept in accounts.json beside the book, readable only by this Mac account.
Accounts are made on the Mac with account.py. There is no sign-up page.

Signing in (phone number and password) gives the browser a random token. The engine keeps only
the token's hash, in memory, so restarting the engine signs everyone out.
"""
import hashlib
import hmac
import json
import secrets
import threading
import time
from pathlib import Path

import env

ROUNDS = 600_000              # rounds of PBKDF2-HMAC-SHA256: what makes guessing a stolen hash slow
SESSION = 30 * 24 * 3600      # seconds a sign-in lasts
ATTEMPTS, WINDOW = 10, 60     # sign-in tries one caller may make in any minute
CEILING = 60                  # sign-in tries everyone together may make in any minute: each costs a slow hash
SHORTEST = 8                  # characters in the shortest password allowed
DIGITS = 10                   # a phone number is told apart by its last ten digits


class TooManyError(Exception):
    """Too many sign-in tries lately."""


def digits(number):
    """A phone number as its last ten digits, so "+1 (555) 010-0199" and "5550100199" are the same."""
    return "".join(c for c in str(number) if c.isdigit())[-DIGITS:]


def slow_hash(password, salt, rounds):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, rounds).hex()


def key(token):
    """What the engine keeps of a token: its hash, so the token itself exists only in the browser."""
    return hashlib.sha256(str(token).encode()).hexdigest()


class Accounts:
    def __init__(self, path, now=time.time, rounds=ROUNDS):
        self.path, self.now, self.rounds = Path(path), now, rounds
        self.lock = threading.Lock()
        self.sessions = {}     # a token's hash -> (the person's name, when the sign-in ends)
        self.tries = {}        # caller -> when each of their recent sign-in tries happened

    def everyone(self):
        """Every account. Read fresh each time, so one made while the engine runs works at once."""
        return json.loads(self.path.read_text()) if self.path.exists() else []

    def add(self, name, number, password):
        """Make an account, or replace that person's. account.py calls this."""
        if len(password) < SHORTEST:
            raise ValueError(f"the password needs at least {SHORTEST} characters")
        if len(digits(number)) < DIGITS:
            raise ValueError(f"the phone number needs at least {DIGITS} digits")
        others = [a for a in self.everyone() if a["name"] != name]
        if any(a["number"] == digits(number) for a in others):
            raise ValueError("another account already has that phone number")
        salt = secrets.token_bytes(16)
        account = {"name": name, "number": digits(number), "salt": salt.hex(),
                   "hash": slow_hash(password, salt, self.rounds), "rounds": self.rounds}
        env.write(self.path, json.dumps([*others, account], indent=1) + "\n")

    def sign_in(self, number, password, caller="here"):
        """A new token for the account with this number and password, or None if they don't match.
        A wrong number and a wrong password look the same from outside. Raises TooManyError past
        the limit: `caller` (who is asking: their address) may try ATTEMPTS times a minute, so a
        stranger guessing can't lock anyone else out, and everyone together CEILING times."""
        with self.lock:
            now = self.now()
            self.tries = {who: kept for who, at in self.tries.items() if (kept := [t for t in at if now - t < WINDOW])}
            if len(self.tries.get(caller, [])) >= ATTEMPTS or sum(map(len, self.tries.values())) >= CEILING:
                raise TooManyError
            self.tries.setdefault(caller, []).append(now)
        account = next((a for a in self.everyone() if a["number"] == digits(number)), None)
        # A number nobody has is hashed all the same, so the answer takes as long either way.
        salt = bytes.fromhex(account["salt"]) if account else bytes(16)
        guess = slow_hash(str(password), salt, account["rounds"] if account else self.rounds)
        # compare_digest takes the same time wherever the first difference is.
        if not account or not hmac.compare_digest(guess, account["hash"]):
            return None
        token = secrets.token_urlsafe(32)     # 32 random bytes
        with self.lock:
            self.sessions[key(token)] = (account["name"], self.now() + SESSION)
        return token

    def who(self, token):
        """Who a token signs in: {"name"}. None if it isn't a live sign-in."""
        with self.lock:
            name, ends = self.sessions.get(key(token), (None, 0))
            if name and ends <= self.now():
                del self.sessions[key(token)]
                name = None
        account = next((a for a in self.everyone() if a["name"] == name), None) if name else None
        return account and {"name": account["name"]}

    def sign_out(self, token):
        with self.lock:
            self.sessions.pop(key(token), None)
