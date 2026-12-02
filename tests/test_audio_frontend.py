"""Tests for the honest audio capability report (no hardware needed)."""
from __future__ import annotations

import unittest

from jarvis_core import audio_frontend


class ClassifyTests(unittest.TestCase):
    def test_virtual_and_loopback_inputs(self):
        for name in ("CABLE Output (VB-Audio Virtual Cable)",
                     "Stereo Mix (Realtek(R) Audio)",
                     "Voicemeeter Out B1",
                     "Primary Sound Capture Driver"):
            self.assertEqual(audio_frontend.classify_input(name), "virtual", name)
            self.assertTrue(audio_frontend.is_virtual_input(name), name)
            self.assertFalse(audio_frontend.is_trusted_command_mic(name), name)

    def test_real_inputs_are_not_virtual(self):
        for name in ("Microphone Array (Realtek(R) Audio)",
                     "Headset Microphone (USB Audio)",
                     "Microphone (USB Audio Device)",
                     "Microphone (Realtek High Definition Audio)"):
            self.assertNotEqual(audio_frontend.classify_input(name), "virtual", name)
            self.assertTrue(audio_frontend.is_trusted_command_mic(name), name)

    def test_phone_and_headset_are_identified(self):
        self.assertEqual(audio_frontend.classify_input("WO Mic Device"), "phone")
        self.assertEqual(audio_frontend.classify_input("Headset Microphone (USB)"), "headset")
        self.assertEqual(audio_frontend.classify_input("USB PnP Sound Device"), "usb")

    def test_empty_input_is_not_trusted(self):
        self.assertFalse(audio_frontend.is_trusted_command_mic(""))
        self.assertFalse(audio_frontend.is_trusted_for_sensitive(""))


class CapabilityTests(unittest.TestCase):
    def test_virtual_input_is_high_risk_and_blocked(self):
        cap = audio_frontend.capabilities("CABLE Output (VB-Audio Virtual Cable)")
        self.assertEqual(cap["kind"], "virtual")
        self.assertFalse(cap["trusted_for_commands"])
        self.assertFalse(cap["trusted_for_sensitive"])
        self.assertEqual(cap["echo_risk"], "high")
        self.assertFalse(cap["realtime_music_separation"])

    def test_plain_microphone_array_does_not_claim_hardware_aec(self):
        cap = audio_frontend.capabilities("Microphone Array (Realtek(R) Audio)")
        self.assertEqual(cap["kind"], "array")
        self.assertEqual(cap["hardware_aec"], "none detected")
        self.assertEqual(cap["echo_risk"], "low")

    def test_speakerphone_name_is_only_a_hint(self):
        cap = audio_frontend.capabilities("Jabra Speak 750")
        self.assertEqual(cap["kind"], "array")
        self.assertIn("likely", cap["hardware_aec"])

    def test_realtime_separation_is_never_claimed(self):
        for name in ("", "Microphone Array (Realtek)",
                     "CABLE Output (VB-Audio Virtual Cable)", "Jabra Speak 750"):
            self.assertFalse(audio_frontend.capabilities(name)["realtime_music_separation"],
                             name)

    def test_backends_are_reported_as_strings(self):
        cap = audio_frontend.capabilities("Microphone (USB Audio)")
        for key in ("software_aec", "noise_suppression",
                    "offline_source_separation", "vad_backend"):
            self.assertIsInstance(cap[key], str)
            self.assertTrue(cap[key])

    def test_report_is_honest_about_virtual_and_music(self):
        cap = audio_frontend.capabilities("CABLE Output (VB-Audio Virtual Cable)")
        report = audio_frontend.report(cap)
        self.assertIn("BLOCKED", report)
        self.assertIn("not implemented", report)
        self.assertNotIn("separates the singer", report)

    def test_recommendations_mention_headset_and_no_guarantee(self):
        cap = audio_frontend.capabilities("Microphone (Realtek High Definition Audio)")
        advice = " ".join(audio_frontend.recommendations(cap))
        self.assertIn("headset", advice.lower())
        self.assertIn("not guaranteed", advice.lower())

    def test_short_summary_is_short(self):
        cap = audio_frontend.capabilities("CABLE Output (VB-Audio Virtual Cable)")
        summary = audio_frontend.short_summary(cap)
        self.assertIn("virtual input blocked", summary)
        self.assertIn("not implemented", summary)


if __name__ == "__main__":
    unittest.main(verbosity=2)
