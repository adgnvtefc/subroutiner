"""Tests for accounts: making one, signing in, and what's kept. The password hash is given few
rounds here so the tests are quick; the real engine uses accounts.ROUNDS."""
import json
import tempfile
import unittest
from pathlib import Path

import account
from accounts import ATTEMPTS, CEILING, SESSION, Accounts, TooManyError, digits

NUMBER = "+15550100199"          # a made-up number (555-01xx numbers are kept for examples)
PASSWORD = "correct horse"
QUICK = 1000


class TestAccounts(unittest.TestCase):
    def setUp(self):
        self.time = 1000.0
        self.path = Path(tempfile.mkdtemp()) / "accounts.json"
        self.accounts = Accounts(self.path, now=lambda: self.time, rounds=QUICK)
        self.accounts.add("me", NUMBER, PASSWORD)

    def test_a_number_is_the_same_however_it_is_typed(self):
        self.assertEqual({digits(n) for n in (NUMBER, "(555) 010-0199", "555 010 0199", "1-555-010-0199")}, {"5550100199"})

    def test_signing_in_gives_a_token_that_says_who_you_are(self):
        token = self.accounts.sign_in("(555) 010-0199", PASSWORD)
        self.assertEqual(self.accounts.who(token), {"name": "me"})
        self.assertIsNone(self.accounts.who("made-up"))
        self.assertIsNone(self.accounts.who(""))

    def test_a_wrong_number_and_a_wrong_password_get_the_same_answer(self):
        self.assertIsNone(self.accounts.sign_in(NUMBER, "wrong horse"))
        self.assertIsNone(self.accounts.sign_in("+15550100100", PASSWORD))
        self.assertIsNone(self.accounts.sign_in("", ""))

    def test_the_file_is_private_and_holds_no_password_and_no_token(self):
        token = self.accounts.sign_in(NUMBER, PASSWORD)
        kept = self.path.read_text()
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(PASSWORD, kept)
        self.assertNotIn(token, kept)
        self.assertEqual(sorted(json.loads(kept)[0]), ["hash", "name", "number", "rounds", "salt"])

    def test_a_sign_in_ends_after_its_time_and_on_sign_out(self):
        token, other = self.accounts.sign_in(NUMBER, PASSWORD), self.accounts.sign_in(NUMBER, PASSWORD)
        self.accounts.sign_out(other)
        self.assertIsNone(self.accounts.who(other))
        self.time += SESSION - 1
        self.assertIsNotNone(self.accounts.who(token))
        self.time += 2
        self.assertIsNone(self.accounts.who(token))

    def test_too_many_tries_in_a_minute_are_refused_even_with_the_right_password(self):
        for _ in range(ATTEMPTS):
            self.accounts.sign_in(NUMBER, "wrong", caller="stranger")
        with self.assertRaises(TooManyError):
            self.accounts.sign_in(NUMBER, PASSWORD, caller="stranger")
        self.assertIsNotNone(self.accounts.sign_in(NUMBER, PASSWORD, caller="me"))   # a stranger guessing doesn't lock me out
        self.time += 61
        self.assertIsNotNone(self.accounts.sign_in(NUMBER, PASSWORD, caller="stranger"))

    def test_everyone_together_has_a_ceiling(self):
        for i in range(CEILING):
            self.accounts.sign_in(NUMBER, "wrong", caller=f"caller {i}")
        with self.assertRaises(TooManyError):
            self.accounts.sign_in(NUMBER, PASSWORD, caller="me")
        self.time += 61
        self.assertIsNotNone(self.accounts.sign_in(NUMBER, PASSWORD, caller="me"))

    def test_an_account_made_while_the_engine_runs_works_at_once_and_a_new_password_replaces_the_old(self):
        self.accounts.add("friend", "+15550100123", "another password")
        self.assertEqual(self.accounts.who(self.accounts.sign_in("5550100123", "another password")), {"name": "friend"})
        self.accounts.add("me", NUMBER, "a newer password")
        self.assertIsNone(self.accounts.sign_in(NUMBER, PASSWORD))
        self.assertIsNotNone(self.accounts.sign_in(NUMBER, "a newer password"))
        self.assertEqual(len(self.accounts.everyone()), 2)

    def test_what_cannot_be_an_account(self):
        for name, number, password in (("x", NUMBER, "short"), ("x", "12345", PASSWORD), ("x", NUMBER, PASSWORD)):   # the last: that number is taken
            with self.assertRaises(ValueError):
                self.accounts.add(name, number, password)

    def test_removing_an_account_ends_its_sign_ins(self):
        token = self.accounts.sign_in(NUMBER, PASSWORD)
        self.path.write_text("[]")
        self.assertIsNone(self.accounts.who(token))


class TestAccountScript(unittest.TestCase):
    """account.py, with a made-up textbot folder and typed answers."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "contacts.json").write_text(json.dumps({"chat": {"me": NUMBER}}))

    def make(self, name, typed, **more):
        typed = list(typed)
        accounts = Accounts(self.root / "accounts.json", rounds=QUICK)
        return account.make(name, textbot=self.root, accounts=accounts, ask=lambda prompt: typed.pop(0), **more)

    def test_it_makes_an_account_from_the_number_textbot_has_and_never_says_the_number(self):
        said = self.make(" Me ", [PASSWORD, PASSWORD])
        self.assertNotIn("555", said)
        accounts = Accounts(self.root / "accounts.json", rounds=QUICK)
        self.assertEqual(accounts.who(accounts.sign_in(NUMBER, PASSWORD)), {"name": "me"})

    def test_it_changes_nothing_for_a_stranger_or_a_mistyped_password(self):
        for name, typed in (("stranger", [PASSWORD, PASSWORD]), ("me", [PASSWORD, "a typo"]), ("me", ["short", "short"])):
            with self.assertRaises(ValueError):
                self.make(name, typed)
        self.assertFalse((self.root / "accounts.json").exists())


if __name__ == "__main__":
    unittest.main()
