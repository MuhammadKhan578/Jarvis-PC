"""Safety tests for the local PC power fast path.

These tests never run a real shutdown, restart or sleep.  Every OS call is
replaced with a fake runner that records the exact argv.
"""
from __future__ import annotations

import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import computer, core, power

ROOT = Path(__file__).resolve().parents[1]
JARVIS_SOURCE = ROOT / "jarvis.py"


class _Result:
    def __init__(self, code=0, out="", err=""):
        self.returncode = code
        self.stdout = out
        self.stderr = err


def _extract_function(name: str):
    """Load one real function from jarvis.py without importing the whole app."""
    text = JARVIS_SOURCE.read_text(encoding="utf-8")
    start = text.index(f"def {name}(")
    end = text.index("\ndef ", start + 1)
    namespace = {"re": re}
    exec(compile(text[start:end], str(JARVIS_SOURCE), "exec"), namespace)
    return namespace[name]


class PowerSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="jarvis-power-")
        self.old_audit = core.AUDIT_FILE
        core.AUDIT_FILE = str(Path(self.tmp.name) / "audit.jsonl")
        self.old_safe = core._SAFETY.get("safe_mode", True)
        self.said = []
        self.say_patch = mock.patch.object(
            power, "_say", side_effect=lambda *a, **k: self.said.append(a))
        self.say_patch.start()
        self.runs = []

        def fake_run(argv, **kwargs):
            self.runs.append(list(argv))
            return _Result(0, "", "")

        self.run_patch = mock.patch.object(power.subprocess, "run", side_effect=fake_run)
        self.fake_run = self.run_patch.start()
        power.reset_pending()

    def tearDown(self):
        self.run_patch.stop()
        self.say_patch.stop()
        power.reset_pending()
        core.AUDIT_FILE = self.old_audit
        core._SAFETY["safe_mode"] = self.old_safe
        self.tmp.cleanup()

    # ------------------------------------------------------------------
    # exact OS commands
    # ------------------------------------------------------------------
    def test_commands_are_exact_and_never_force(self):
        cmds = power.commands()
        self.assertEqual(cmds["shutdown"], ["shutdown.exe", "/s", "/t", "0"])
        self.assertEqual(cmds["restart"], ["shutdown.exe", "/r", "/t", "0"])
        self.assertEqual(cmds["cancel"], ["shutdown.exe", "/a"])
        for argv in cmds.values():
            self.assertNotIn("/f", argv)
            self.assertNotIn("-f", argv)

    # ------------------------------------------------------------------
    # request / confirm
    # ------------------------------------------------------------------
    def test_request_does_not_execute(self):
        message = power.request("shutdown")
        self.assertIn("Confirm PC shutdown", message)
        self.assertIn("Nothing has been done yet", message)
        self.assertEqual(self.runs, [])
        self.assertEqual(power.pending_action(), "shutdown")

    def test_confirm_runs_exact_shutdown_without_force(self):
        power.request("shutdown")
        message = power.confirm("shutdown")
        self.assertEqual(self.runs, [["shutdown.exe", "/s", "/t", "0"]])
        self.assertIn("Shutdown command issued", message)
        self.assertEqual(power.pending_action(), "")

    def test_confirm_restart_runs_exact_restart(self):
        power.request("restart")
        power.confirm("restart")
        self.assertEqual(self.runs, [["shutdown.exe", "/r", "/t", "0"]])

    def test_confirm_without_request_is_honest_and_does_nothing(self):
        message = power.confirm("shutdown")
        self.assertEqual(self.runs, [])
        self.assertIn("No pending PC shutdown request", message)
        self.assertIn("Nothing has been done yet", message)

    def test_confirmation_expires(self):
        power.request("shutdown")
        power._PENDING["shutdown"]["expires"] = time.time() - 1
        message = power.confirm("shutdown")
        self.assertEqual(self.runs, [])
        self.assertIn("expired", message)

    def test_confirm_can_only_be_used_once(self):
        power.request("shutdown")
        power.confirm("shutdown")
        message = power.confirm("shutdown")
        self.assertEqual(len(self.runs), 1)
        self.assertIn("No pending PC shutdown request", message)

    def test_failed_command_is_not_reported_as_success(self):
        def failing(argv, **kwargs):
            self.runs.append(list(argv))
            return _Result(5, "", "Access is denied.")

        self.fake_run.side_effect = failing
        power.request("shutdown")
        message = power.confirm("shutdown")
        self.assertIn("failed (5)", message)
        self.assertNotIn("Shutdown command issued", message)

    # ------------------------------------------------------------------
    # model / tool cannot self-confirm
    # ------------------------------------------------------------------
    def test_tool_cannot_self_confirm_even_with_pending_request(self):
        power.request("shutdown")
        message = power.run_action("shutdown", confirmed=True)
        self.assertEqual(self.runs, [])
        self.assertIn("CONFIRMATION REQUIRED", message)
        self.assertEqual(power.pending_action(), "shutdown")

    def test_tool_cannot_self_confirm_without_request(self):
        message = power.run_action("shutdown", confirmed=True)
        self.assertEqual(self.runs, [])
        self.assertIn("CONFIRMATION REQUIRED", message)

    def test_legacy_power_action_wrapper_blocks_tool_confirmation(self):
        power_action = _extract_function("power_action")
        message = power_action("shutdown", True)
        self.assertEqual(self.runs, [])
        self.assertIn("CONFIRMATION REQUIRED", message)

    def test_system_operation_cannot_bypass_with_confirmed_true(self):
        power_action = _extract_function("power_action")
        saved = core.G.get("power_action")
        core.G["power_action"] = power_action
        core._SAFETY["safe_mode"] = False  # even with safe mode off
        try:
            message = computer.system_operation("power", value="shutdown", confirmed=True)
        finally:
            if saved is None:
                core.G.pop("power_action", None)
            else:
                core.G["power_action"] = saved
        self.assertEqual(self.runs, [])
        self.assertIn("CONFIRMATION REQUIRED", message)

    # ------------------------------------------------------------------
    # local hook parsing
    # ------------------------------------------------------------------
    def test_local_hook_requests_then_confirms(self):
        self.assertTrue(power.command_hook("shutdown"))
        self.assertEqual(self.runs, [])
        self.assertEqual(power.pending_action(), "shutdown")
        self.assertTrue(power.command_hook("confirm shutdown"))
        self.assertEqual(self.runs, [["shutdown.exe", "/s", "/t", "0"]])

    def test_common_shutdown_phrasings(self):
        for text in ("shutdown", "shut down", "shutdown pc now",
                     "pc shutdown karo", "computer ko band karo",
                     "please shutdown the pc", "turn off the pc",
                     "power off computer", "shut the pc down"):
            power.reset_pending()
            self.assertTrue(power.command_hook(text), text)
            self.assertEqual(power.pending_action(), "shutdown", text)

    def test_natural_shutdown_phrasings_from_the_audit(self):
        # Regression for AUDIT v2.4.7 issue 01: adverbs/possessives used to
        # stop the local matcher, so these went to Gemini instead.
        for text in ("PC shutdown karo immediately",
                     "mera computer abhi band kar do",
                     "computer ko band kar do",
                     "JARVIS, PC shutdown karo immediately",
                     "shut down my PC right now",
                     "yar computer ko foran band kar do",
                     "please shut down the pc right away"):
            power.reset_pending()
            self.assertTrue(power.command_hook(text), text)
            self.assertEqual(power.pending_action(), "shutdown", text)

    def test_wake_word_in_front_does_not_block_power(self):
        self.assertTrue(power.command_hook("Jarvis, shut down the PC"))
        self.assertEqual(power.pending_action(), "shutdown")

    def test_shutdown_jarvis_stays_a_process_exit(self):
        power.reset_pending()
        self.assertFalse(power.command_hook("shutdown jarvis"))
        self.assertFalse(power.command_hook("exit jarvis"))
        self.assertEqual(power.pending_action(), "")

    def test_sleep_requires_a_pc_target(self):
        self.assertFalse(power.command_hook("sleep"))
        self.assertFalse(power.command_hook("go to sleep"))
        self.assertTrue(power.command_hook("sleep pc"))
        self.assertEqual(power.pending_action(), "sleep")

    def test_bare_yes_does_not_confirm(self):
        power.request("shutdown")
        self.assertFalse(power.command_hook("yes"))
        self.assertEqual(self.runs, [])
        self.assertEqual(power.pending_action(), "shutdown")

    def test_cancel_uses_shutdown_a(self):
        self.assertTrue(power.command_hook("cancel shutdown"))
        self.assertEqual(self.runs, [["shutdown.exe", "/a"]])

    # ------------------------------------------------------------------
    # remote callers
    # ------------------------------------------------------------------
    def test_remote_shutdown_is_blocked(self):
        token = core.set_command_source("phone")
        try:
            self.assertTrue(power.command_hook("shutdown"))
        finally:
            core.reset_command_source(token)
        self.assertEqual(self.runs, [])
        self.assertEqual(power.pending_action(), "")
        self.assertTrue(any("Remote power commands are blocked" in str(a)
                            for a in self.said))

    def test_remote_confirmation_is_blocked(self):
        power.request("shutdown")
        token = core.set_command_source("device_link")
        try:
            self.assertTrue(power.command_hook("confirm shutdown"))
        finally:
            core.reset_command_source(token)
        self.assertEqual(self.runs, [])
        self.assertEqual(power.pending_action(), "shutdown")

    # ------------------------------------------------------------------
    # exit-versus-power separation
    # ------------------------------------------------------------------
    def test_bare_shutdown_is_not_a_process_exit(self):
        is_exit = _extract_function("_is_exit_command")
        for text in ("shutdown", "shut down", "shutdown pc", "pc shutdown now"):
            self.assertFalse(is_exit(text), text)
        for text in ("exit jarvis", "quit jarvis", "terminate jarvis",
                     "shutdown jarvis", "jarvis shutdown", "shut down jarvis"):
            self.assertTrue(is_exit(text), text)

    # ------------------------------------------------------------------
    # dangerous PowerShell coverage
    # ------------------------------------------------------------------
    def test_windows_power_commands_are_dangerous(self):
        for command in ("Stop-Computer -Force",
                        "Restart-Computer",
                        "shutdown -s -t 0",
                        "shutdown /r /t 0",
                        "rundll32.exe user32.dll,ExitWindowsEx",
                        "logoff"):
            self.assertTrue(core.powershell_is_dangerous(command), command)


class QuickShutdownTests(unittest.TestCase):
    """Quick shutdown is an explicit local opt-in with a safe fallback."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="jarvis-quick-")
        self.old_audit = core.AUDIT_FILE
        self.old_config = core.CONFIG_FILE
        core.AUDIT_FILE = str(Path(self.tmp.name) / "audit.jsonl")
        core.CONFIG_FILE = str(Path(self.tmp.name) / "config.json")
        self.old_safe = core._SAFETY.get("safe_mode", True)
        self.said = []
        self.say_patch = mock.patch.object(
            power, "_say", side_effect=lambda *a, **k: self.said.append(a))
        self.say_patch.start()
        self.runs = []

        def fake_run(argv, **kwargs):
            self.runs.append(list(argv))
            return _Result(0, "", "")

        self.run_patch = mock.patch.object(power.subprocess, "run", side_effect=fake_run)
        self.run_patch.start()
        power.reset_pending()
        power.clear_utterance_context()
        power.set_quick_shutdown(False)

    def tearDown(self):
        self.run_patch.stop()
        self.say_patch.stop()
        power.reset_pending()
        power.clear_utterance_context()
        core.AUDIT_FILE = self.old_audit
        core.CONFIG_FILE = self.old_config
        core._SAFETY["safe_mode"] = self.old_safe
        self.tmp.cleanup()

    def _enable(self):
        power.set_quick_shutdown(True)
        self.assertTrue(power.quick_shutdown_enabled())

    def test_off_by_default_keeps_two_turn_confirmation(self):
        self.assertFalse(power.quick_shutdown_enabled())
        self.assertTrue(power.command_hook(
            "pc shutdown karo immediately", confidence=0.99,
            owner_verified=True, authenticated=True))
        self.assertEqual(self.runs, [])
        self.assertEqual(power.pending_action(), "shutdown")

    def test_enabled_verified_owner_high_confidence_shuts_down_once(self):
        self._enable()
        self.assertTrue(power.command_hook(
            "PC shutdown karo immediately", confidence=0.99,
            owner_verified=True, authenticated=True))
        self.assertEqual(self.runs, [["shutdown.exe", "/s", "/t", "0"]])
        self.assertEqual(power.pending_action(), "")
        # A second identical utterance would be a fresh command; tests do not
        # run it here because they must never touch the real OS.
        self.assertEqual(len(self.runs), 1)

    def test_low_confidence_falls_back_to_confirmation(self):
        self._enable()
        self.assertTrue(power.command_hook(
            "PC shutdown karo", confidence=0.60,
            owner_verified=True, authenticated=True))
        self.assertEqual(self.runs, [])
        self.assertEqual(power.pending_action(), "shutdown")

    def test_unverified_speaker_falls_back_to_confirmation(self):
        self._enable()
        self.assertTrue(power.command_hook(
            "PC shutdown karo", confidence=0.99,
            owner_verified=False, authenticated=True))
        self.assertEqual(self.runs, [])
        self.assertEqual(power.pending_action(), "shutdown")

    def test_unauthenticated_session_falls_back(self):
        self._enable()
        self.assertTrue(power.command_hook(
            "PC shutdown karo", confidence=0.99,
            owner_verified=True, authenticated=False))
        self.assertEqual(self.runs, [])
        self.assertEqual(power.pending_action(), "shutdown")

    def test_remote_caller_cannot_use_quick_shutdown(self):
        self._enable()
        token = core.set_command_source("device_link")
        try:
            self.assertTrue(power.command_hook(
                "PC shutdown karo", confidence=0.99,
                owner_verified=True, authenticated=True))
        finally:
            core.reset_command_source(token)
        self.assertEqual(self.runs, [])
        self.assertEqual(power.pending_action(), "")

    def test_quick_mode_only_covers_shutdown_not_restart(self):
        self._enable()
        self.assertTrue(power.command_hook(
            "restart the pc", confidence=0.99,
            owner_verified=True, authenticated=True))
        self.assertEqual(self.runs, [])
        self.assertEqual(power.pending_action(), "restart")

    def test_setting_phrases_are_local_only(self):
        self.assertTrue(power.command_hook("quick shutdown on"))
        self.assertTrue(power.quick_shutdown_enabled())
        self.assertTrue(power.command_hook("quick shutdown status"))
        self.assertTrue(power.command_hook("quick shutdown off"))
        self.assertFalse(power.quick_shutdown_enabled())

        self.assertTrue(power.command_hook("quick shutdown on"))
        token = core.set_command_source("phone")
        try:
            self.assertTrue(power.command_hook("quick shutdown off"))
        finally:
            core.reset_command_source(token)
        self.assertTrue(power.quick_shutdown_enabled(),
                        "a remote caller must not disable quick mode either")

    def test_utterance_context_is_single_use(self):
        self._enable()
        power.set_utterance_context(confidence=0.99, owner_verified=True,
                                    authenticated=True)
        self.assertTrue(power.command_hook("pc shutdown karo"))
        self.assertEqual(len(self.runs), 1)
        power.reset_pending()
        # The context was consumed; the next bare utterance has no confidence.
        self.assertTrue(power.command_hook("pc shutdown karo"))
        self.assertEqual(self.runs, [["shutdown.exe", "/s", "/t", "0"]])
        self.assertEqual(power.pending_action(), "shutdown")


if __name__ == "__main__":
    unittest.main(verbosity=2)
