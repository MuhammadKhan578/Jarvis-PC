"""Tests for the shared natural-language clean-up module.

These are pure text tests: no microphone, no Gemini and no network.
"""
from __future__ import annotations

import unittest

from jarvis_core import nlu


class NormalizeTests(unittest.TestCase):
    def test_hesitations_and_politeness_are_removed(self):
        self.assertEqual(nlu.normalize("umm ah open uh chrome"), "open chrome")
        self.assertEqual(nlu.normalize("please open chrome"), "open chrome")
        self.assertEqual(nlu.normalize("open chrome please"), "open chrome")

    def test_known_misheard_wake_words_are_repaired(self):
        self.assertEqual(nlu.normalize("hey jervis"), "hey jarvis")
        self.assertEqual(nlu.normalize("Hey Jervis"), "Hey Jarvis")
        self.assertEqual(nlu.normalize("hey jarvas"), "hey jarvis")

    def test_real_names_are_not_rewritten(self):
        # "Travis Scott" is a music artist, not a misheard wake word.
        self.assertEqual(nlu.normalize("play travis scott"), "play travis scott")

    def test_roman_urdu_spellings_are_repaired(self):
        self.assertEqual(nlu.normalize("chrome chlao"), "chrome chalao")
        self.assertEqual(nlu.normalize("music bnd karo"), "music band karo")

    def test_stuttered_command_words_are_collapsed(self):
        self.assertEqual(nlu.normalize("open open chrome"), "open chrome")
        self.assertEqual(nlu.normalize("no no no"), "no")

    def test_intentional_emphasis_is_not_collapsed(self):
        self.assertEqual(nlu.normalize("very very good"), "very very good")

    def test_punctuation_is_cleaned_without_losing_words(self):
        self.assertEqual(nlu.normalize("Hello,  Jarvis!!  open chrome?"),
                         "Hello Jarvis open chrome")

    def test_urdu_script_is_preserved(self):
        self.assertEqual(nlu.normalize("موسیقی چلاؤ"), "موسیقی چلاؤ")
        self.assertTrue(nlu.is_urdu_script("موسیقی چلاؤ"))
        self.assertFalse(nlu.is_urdu_script("play music"))

    def test_noise_only_text_becomes_empty(self):
        self.assertEqual(nlu.normalize("please umm ah"), "")


class SpeechNormalizeTests(unittest.TestCase):
    def test_fillers_are_removed_before_a_command(self):
        self.assertEqual(nlu.normalize_for_speech("umm ah yar please open chrome"),
                         "open chrome")
        self.assertEqual(nlu.normalize_for_speech("acha open chrome"),
                         "open chrome")

    def test_lone_answer_words_survive(self):
        for word in ("yes", "no", "ok", "okay", "acha", "stop", "cancel"):
            self.assertEqual(nlu.normalize_for_speech(word), word, word)

    def test_pure_noise_is_dropped(self):
        self.assertEqual(nlu.normalize_for_speech("please"), "")
        self.assertEqual(nlu.normalize_for_speech("umm"), "")
        self.assertEqual(nlu.normalize_for_speech("yaar"), "")

    def test_correction_marker_replaces_the_previous_command(self):
        self.assertEqual(nlu.normalize_for_speech("no, open chrome"), "open chrome")
        self.assertEqual(nlu.normalize_for_speech("nahi weather batao"), "weather batao")
        self.assertEqual(nlu.normalize_for_speech("matlab play music"), "play music")

    def test_bare_no_is_not_treated_as_noise(self):
        self.assertEqual(nlu.normalize_for_speech("no"), "no")

    def test_mixed_language_command_survives(self):
        self.assertEqual(nlu.normalize_for_speech("please youtube pe music chalao"),
                         "youtube pe music chalao")
        self.assertEqual(nlu.normalize_for_speech("کروم کھولو"), "کروم کھولو")


class CorrectionTests(unittest.TestCase):
    def test_correction_marker_replaces_the_command(self):
        self.assertEqual(nlu.correction("no, open chrome"), (True, "open chrome"))
        self.assertEqual(nlu.correction("nahi weather batao"), (True, "weather batao"))
        self.assertEqual(nlu.correction("matlab open chrome"), (True, "open chrome"))
        self.assertEqual(nlu.correction("i mean play music"), (True, "play music"))

    def test_repeated_correction_markers_are_consumed(self):
        self.assertEqual(nlu.correction("no no open chrome"), (True, "open chrome"))

    def test_normal_command_is_not_a_correction(self):
        self.assertEqual(nlu.correction("open chrome"), (False, "open chrome"))

    def test_bare_correction_has_no_replacement(self):
        self.assertEqual(nlu.correction("no"), (True, ""))
        self.assertEqual(nlu.correction("nahi"), (True, ""))


class IncompleteTests(unittest.TestCase):
    def test_trailing_connector_is_incomplete(self):
        for text in ("open chrome and", "volume ko", "play music phir"):
            self.assertTrue(nlu.is_incomplete(text), text)

    def test_ellipsis_is_incomplete(self):
        self.assertTrue(nlu.is_incomplete("open chrome..."))
        self.assertTrue(nlu.is_incomplete("open chrome\u2026"))

    def test_complete_sentence_is_not_incomplete(self):
        for text in ("open chrome", "chrome kholo", "play music on youtube"):
            self.assertFalse(nlu.is_incomplete(text), text)


class AnalyzeTests(unittest.TestCase):
    def test_clear_command(self):
        result = nlu.analyze("please open chrome")
        self.assertEqual(result.command, "open chrome")
        self.assertEqual(result.ambiguity, "clear")
        self.assertFalse(result.correction)

    def test_pronoun_only_command_needs_clarification(self):
        for text in ("isko", "do it", "same again"):
            self.assertTrue(nlu.analyze(text).needs_clarification(), text)

    def test_filler_only_command_needs_clarification(self):
        self.assertTrue(nlu.analyze("acha").needs_clarification())
        self.assertTrue(nlu.analyze("please yaar").needs_clarification())
        self.assertTrue(nlu.analyze("matlab").needs_clarification())

    def test_correction_is_understood(self):
        result = nlu.analyze("no, open chrome")
        self.assertTrue(result.correction)
        self.assertEqual(result.command, "open chrome")
        self.assertEqual(result.ambiguity, "clear")

    def test_bare_no_asks_for_the_replacement(self):
        result = nlu.analyze("no")
        self.assertTrue(result.correction)
        self.assertEqual(result.ambiguity, "clarify")
        self.assertEqual(result.command, "")
        self.assertTrue(result.needs_clarification())

    def test_unfinished_sentence_needs_clarification(self):
        result = nlu.analyze("open chrome and")
        self.assertTrue(result.incomplete)
        self.assertTrue(result.needs_clarification())
        self.assertEqual(result.command, "open chrome and")

    def test_mixed_and_urdu_commands_are_clear(self):
        self.assertEqual(nlu.analyze("youtube pe music chalao").ambiguity, "clear")
        self.assertEqual(nlu.analyze("موسیقی چلاؤ").ambiguity, "clear")

    def test_pure_noise_is_empty(self):
        self.assertEqual(nlu.analyze("umm ah please").ambiguity, "empty")


if __name__ == "__main__":
    unittest.main(verbosity=2)
