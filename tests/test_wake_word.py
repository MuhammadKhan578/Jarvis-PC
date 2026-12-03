"""Regression tests for wake-word detection and the Travis/Jarvis confusion."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from jarvis_core import nlu

ROOT = Path(__file__).resolve().parents[1]
JARVIS_SOURCE = ROOT / "jarvis.py"


def _roman_fix_function():
    text = JARVIS_SOURCE.read_text(encoding="utf-8")
    start = text.index("_ROMAN_FIXES = {")
    end = text.index("def _recognize_speech(")
    namespace = {"re": re}
    exec(compile(text[start:end], str(JARVIS_SOURCE), "exec"), namespace)
    return namespace["_fix_roman_command"]


class WakeWordTests(unittest.TestCase):
    def test_clear_wake_words(self):
        self.assertEqual(nlu.find_wake("Hey Jarvis open chrome"), "jarvis")
        self.assertEqual(nlu.find_wake("JARVIS, volume kam karo"), "jarvis")
        self.assertEqual(nlu.find_wake("hey jervis play music"), "jervis")

    def test_travis_is_not_a_wake_word_on_its_own(self):
        for text in ("Travis Scott", "play Travis Scott", "Travis is a singer",
                     "I watched the Travis Scott concert", "put on a travis song"):
            self.assertIsNone(nlu.find_wake(text), text)

    def test_hey_travis_is_still_accepted_as_a_misheard_wake(self):
        self.assertEqual(nlu.find_wake("hey travis open chrome"), "travis")
        self.assertEqual(nlu.find_wake("hi travis what is the time"), "travis")

    def test_strip_wake_removes_only_the_hit(self):
        self.assertEqual(nlu.strip_wake("hey jarvis open chrome", "jarvis"),
                         "open chrome")
        self.assertEqual(nlu.strip_wake("jarvis play travis scott", "jarvis"),
                         "play travis scott")

    def test_travis_is_never_rewritten_to_jarvis(self):
        fix = _roman_fix_function()
        self.assertEqual(fix("play travis scott"), "play travis scott")
        # Real misheard wake words are still repaired.
        self.assertEqual(fix("hey jervis"), "hey jarvis")

    def test_jarvis_source_delegates_to_shared_nlu(self):
        text = JARVIS_SOURCE.read_text(encoding="utf-8")
        self.assertIn("from jarvis_core.nlu import find_wake", text)
        self.assertIn("from jarvis_core.nlu import strip_wake", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
