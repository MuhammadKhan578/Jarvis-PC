"""Privacy ordering and confidence-heuristic tests for the microphone path.

These are source/unit checks only.  They do not open a microphone and do not
send any audio anywhere.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JARVIS_SOURCE = ROOT / "jarvis.py"


def _extract_function(name: str):
    text = JARVIS_SOURCE.read_text(encoding="utf-8")
    start = text.index(f"def {name}(")
    end = text.index("\ndef ", start + 1)
    namespace = {"re": re}
    exec(compile(text[start:end], str(JARVIS_SOURCE), "exec"), namespace)
    return namespace[name]


class VoicePrivacyOrderTests(unittest.TestCase):
    def setUp(self):
        self.source = JARVIS_SOURCE.read_text(encoding="utf-8")
        start = self.source.index("def mic_listener(")
        self.listener = self.source[start:]

    def test_speaker_verification_runs_before_cloud_recognition(self):
        verify_at = self.listener.index("voice_id.verify(")
        cloud_at = self.listener.index("_recognize_speech(recognizer")
        self.assertLess(verify_at, cloud_at,
                        "speaker verification must run before Google STT")

    def test_rejected_speaker_skips_the_cloud_request(self):
        block = self.listener[:self.listener.index("_recognize_speech(recognizer")]
        rejected = block.index("if not voice_ok:")
        self.assertIn("continue", block[rejected:rejected + 600])

    def test_verification_uses_the_raw_clip_not_the_boosted_copy(self):
        verify_line = next(line for line in self.listener.splitlines()
                           if "voice_id.verify(" in line)
        self.assertIn("audio.frame_data", verify_line)
        self.assertIn("audio.sample_rate", verify_line)

    def test_queued_voice_commands_carry_provenance(self):
        self.assertIn("_mark_utterance(confidence, voice_ok, True)", self.listener)


class ConfidenceHeuristicTests(unittest.TestCase):
    def setUp(self):
        self.confidence = _extract_function("_speech_confidence")

    def test_one_word_is_not_confident(self):
        self.assertEqual(self.confidence("shutdown", {"peak": 300, "voiced": 1.0}), 0.0)

    def test_clean_long_utterance_is_high(self):
        score = self.confidence("pc shutdown karo immediately",
                                {"peak": 400, "voiced": 1.2})
        self.assertGreaterEqual(score, 0.90)
        self.assertLessEqual(score, 0.95)

    def test_quiet_short_utterance_is_below_quick_threshold(self):
        score = self.confidence("shutdown pc", {"peak": 90, "voiced": 0.3})
        self.assertLess(score, 0.90)

    def test_missing_info_is_not_invented(self):
        self.assertLess(self.confidence("shutdown pc now", None), 0.90)


if __name__ == "__main__":
    unittest.main(verbosity=2)
