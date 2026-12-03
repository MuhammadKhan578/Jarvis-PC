"""Tests for the central critical-action permission registry.

No real deletion, email, purchase, shutdown or robot movement is performed.
"""
from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import core, permissions


class PermissionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="jarvis-perm-")
        self.old_audit = core.AUDIT_FILE
        self.old_config = core.CONFIG_FILE
        core.AUDIT_FILE = str(Path(self.tmp.name) / "audit.jsonl")
        core.CONFIG_FILE = str(Path(self.tmp.name) / "config.json")
        self.old_safe = core._SAFETY.get("safe_mode", True)
        core._SAFETY["safe_mode"] = True
        permissions.clear()
        permissions.set_strict_mode(False)

    def tearDown(self):
        permissions.clear()
        core.AUDIT_FILE = self.old_audit
        core.CONFIG_FILE = self.old_config
        core._SAFETY["safe_mode"] = self.old_safe
        self.tmp.cleanup()

    def _remote(self, source="device_link"):
        return core.set_command_source(source)

    # -- classification --------------------------------------------------
    def test_critical_tools_are_classified(self):
        expected = {
            "power": "power",
            "system_operation:power": "power",
            "file_operation:delete": "file_delete",
            "file_operation:overwrite": "file_delete",
            "email_operation:send": "message_send",
            "send_email": "message_send",
            "commerce_operation:order": "purchase",
            "commerce_operation:cart_checkout": "purchase",
            "system_operation:kill": "admin_change",
            "robot_move": "robot_move",
        }
        for tool, clazz in expected.items():
            self.assertEqual(permissions.classify(tool), clazz, tool)

    def test_ordinary_tools_are_not_critical(self):
        for tool in ("browser_operation:open", "ui_operation:click",
                     "memory_operation:save", "research_operation:search",
                     "calendar_operation:add"):
            self.assertEqual(permissions.classify(tool), "", tool)

    # -- default mode ----------------------------------------------------
    def test_remote_confirmation_is_blocked_for_power_and_robot(self):
        for tool in ("power", "robot_move"):
            token = self._remote("phone")
            try:
                message = core.guard(tool, True, "Do the critical thing.")
            finally:
                core.reset_command_source(token)
            self.assertIn("REMOTE APPROVAL BLOCKED", message, tool)

    def test_remote_confirmation_keeps_working_for_phone_approved_messages(self):
        # Preserved existing behaviour: a verified phone caller can confirm an
        # outbound call/email, but never PC power or a robot move.
        token = self._remote("phone")
        try:
            self.assertIsNone(core.guard(
                "phone_line_call", True, "Place a real outbound call."))
        finally:
            core.reset_command_source(token)

    def test_remote_confirmation_is_allowed_for_ordinary_actions(self):
        token = self._remote()
        try:
            self.assertIsNone(core.guard("ui_operation:click", True, "Click Save."))
        finally:
            core.reset_command_source(token)

    def test_local_confirmation_still_works(self):
        self.assertIsNone(core.guard("file_operation:delete", True, "Delete 'a.txt'."))

    def test_unconfirmed_critical_action_still_gets_normal_message(self):
        message = core.guard("email_operation:send", False, "Send the email.")
        self.assertIn("CONFIRMATION REQUIRED", message)

    # -- strict mode -----------------------------------------------------
    def test_strict_mode_requires_a_local_code(self):
        permissions.set_strict_mode(True)
        blocked = core.guard("email_operation:send", True, "Send the email.")
        self.assertIn("LOCAL APPROVAL REQUIRED", blocked)
        self.assertRegex(blocked, r"approve [A-F0-9]{6}")

        # Still blocked before the local approval phrase.
        self.assertIn("LOCAL APPROVAL REQUIRED",
                      core.guard("email_operation:send", True, "Send the email."))

        permissions.clear()
        issue = permissions.request("message_send", "Send the email.")
        self.assertTrue(issue["ok"], issue)
        permissions.approve(issue["code"])
        self.assertIsNone(core.guard("email_operation:send", True, "Send the email."))
        # The code is single-use, so the same approval cannot be replayed.
        self.assertIn("LOCAL APPROVAL REQUIRED",
                      core.guard("email_operation:send", True, "Send the email."))

    def test_approval_is_bound_to_action_and_detail(self):
        issue = permissions.request("message_send", "Send the email to A.")
        permissions.approve(issue["code"])
        self.assertFalse(permissions.consume("purchase", "Send the email to A."))
        self.assertFalse(permissions.consume("message_send", "Send a different email."))

    def test_remote_cannot_request_or_approve(self):
        token = self._remote("phone")
        try:
            self.assertFalse(permissions.request("purchase", "Buy it.")["ok"])
            issue = None
        finally:
            core.reset_command_source(token)
        issue = permissions.request("purchase", "Buy it.")
        self.assertTrue(issue["ok"])
        token = self._remote("asterisk")
        try:
            message = permissions.approve(issue["code"])
        finally:
            core.reset_command_source(token)
        self.assertIn("local user", message)
        self.assertFalse(permissions.consume("purchase", "Buy it."))

    def test_expired_code_cannot_be_used(self):
        base = 1_000_000.0
        with mock.patch.object(permissions.time, "time", return_value=base):
            issue = permissions.request("file_delete", "Delete 'a.txt'.")
            permissions.approve(issue["code"])
        with mock.patch.object(permissions.time, "time",
                               return_value=base + permissions.TTL_SECONDS + 5):
            self.assertFalse(permissions.consume("file_delete", "Delete 'a.txt'."))

    def test_status_is_honest(self):
        text = permissions.operation("status")
        self.assertIn("compatible", text)
        self.assertIn("purchase", text)
        self.assertIn("No pending approval codes", text)

    def test_unknown_class_is_rejected(self):
        self.assertFalse(permissions.request("nonsense")["ok"])

    def test_tool_operation_can_request_but_not_approve(self):
        self.assertIn("Unknown permission action", permissions.permission_operation("approve"))
        text = permissions.permission_operation(
            "request", "message_send", "Send the email.")
        self.assertIn("approve", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
