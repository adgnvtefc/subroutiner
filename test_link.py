"""Tests for link_textbot.py, on throwaway copies of the three files it changes."""
import json
import tempfile
import unittest
from pathlib import Path

import env
import link_textbot


class TestLink(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.textbot, self.home = root / "textbot", root / "home"
        self.textbot.mkdir()
        self.home.mkdir()
        (self.textbot / ".env").write_text("NOTIFY_TOKEN_JEWELS=jewels-token\n")
        (self.textbot / "contacts.json").write_text(json.dumps({"jewels": {"alice": "+15550001"}, "chat": {"carol": "+15550003", "dave": "+15550004"}}))

    def test_it_links_one_person(self):
        did = link_textbot.link(" Carol ", self.textbot, self.home)
        self.assertEqual(len(did), 3)
        token = env.load(self.textbot / ".env")["NOTIFY_TOKEN_SUBROUTINER"]
        self.assertGreater(len(token), 40)
        self.assertEqual(env.load(self.textbot / ".env")["NOTIFY_TOKEN_JEWELS"], "jewels-token")      # the other apps' tokens stay
        self.assertEqual(env.load(self.home / "env"), {"TEXTBOT_TOKEN": token})
        contacts = json.loads((self.textbot / "contacts.json").read_text())
        self.assertEqual(contacts["subroutiner"], {"carol": "+15550003"})
        self.assertEqual(contacts["jewels"], {"alice": "+15550001"})
        for path in (self.textbot / ".env", self.textbot / "contacts.json", self.home / "env"):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600, path.name)
        # No number and no token in what it says it did.
        self.assertFalse(any(secret in " ".join(did) for secret in (token, "+1555")))

    def test_again_changes_nothing_and_a_second_person_is_added_beside_the_first(self):
        link_textbot.link("carol", self.textbot, self.home)
        token = env.load(self.home / "env")["TEXTBOT_TOKEN"]
        self.assertEqual(link_textbot.link("carol", self.textbot, self.home), ["nothing to change: it was already linked"])
        link_textbot.link("dave", self.textbot, self.home)
        self.assertEqual(env.load(self.home / "env")["TEXTBOT_TOKEN"], token)
        self.assertEqual(json.loads((self.textbot / "contacts.json").read_text())["subroutiner"], {"carol": "+15550003", "dave": "+15550004"})

    def test_someone_the_chatbot_does_not_answer_cannot_be_linked(self):
        with self.assertRaisesRegex(ValueError, "'alice' isn't under \"chat\""):
            link_textbot.link("alice", self.textbot, self.home)
        self.assertNotIn("NOTIFY_TOKEN_SUBROUTINER", (self.textbot / ".env").read_text())


if __name__ == "__main__":
    unittest.main()
