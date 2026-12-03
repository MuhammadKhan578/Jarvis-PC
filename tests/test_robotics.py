"""Tests for the safe robotics simulator and its confirmation rules."""
from __future__ import annotations

import unittest
from unittest import mock

from jarvis_core import core, robotics


class SimulatorTests(unittest.TestCase):
    def setUp(self):
        self.ctl = robotics.reset_controller()
        self.ctl.adapter.connect()

    def test_status_is_labelled_simulated(self):
        text = self.ctl.status_text()
        self.assertIn("SIMULATED", text)
        self.assertIn("no hardware", text)
        self.assertTrue(self.ctl.is_simulated())

    def test_default_adapter_is_not_real(self):
        self.assertFalse(robotics.RobotAdapter().is_simulated)
        with self.assertRaises(robotics.RobotUnavailable):
            robotics.RobotAdapter().state()

    def test_move_needs_confirmation_and_does_not_move(self):
        before = self.ctl.status()["state"]["position"]
        result = self.ctl.request_move(0.2, 0.1, 0.3, 0.1)
        self.assertTrue(result["ok"])
        self.assertTrue(result["needs_confirmation"])
        self.assertEqual(self.ctl.status()["state"]["position"], before)
        self.assertIn("Nothing moved yet", result["message"])

    def test_confirmed_move_runs_in_simulation_only(self):
        self.ctl.request_move(0.2, 0.1, 0.3, 0.1)
        reply = self.ctl.confirm_move()
        self.assertIn("SIMULATION ONLY", reply)
        self.assertIn("No physical robot", reply)
        pos = self.ctl.status()["state"]["position"]
        self.assertAlmostEqual(pos["x"], 0.2, places=3)
        self.assertAlmostEqual(pos["y"], 0.1, places=3)
        self.assertAlmostEqual(pos["z"], 0.3, places=3)

    def test_guest_cannot_request_a_move(self):
        self.ctl.set_permission("guest")
        result = self.ctl.request_move(0.1, 0.0, 0.1, 0.1)
        self.assertFalse(result["ok"])
        self.assertIn("Guest", result["error"])

    def test_speed_and_workspace_limits_are_enforced(self):
        too_fast = self.ctl.request_move(0.1, 0.0, 0.1, 9.0)
        self.assertFalse(too_fast["ok"])
        self.assertIn("exceeds the limit", too_fast["error"])
        outside = self.ctl.request_move(5.0, 0.0, 0.1, 0.1)
        self.assertFalse(outside["ok"])
        self.assertIn("outside the safe workspace", outside["error"])

    def test_step_limit_is_enforced(self):
        self.ctl.request_move(0.9, 0.9, 0.9, 0.1)
        result = self.ctl.request_move(1.0, 1.0, 1.0, 0.1)
        self.assertFalse(result["ok"])
        self.assertIn("per-move limit", result["error"])

    def test_non_finite_values_are_rejected(self):
        result = self.ctl.request_move(float("nan"), 0.0, 0.0, 0.1)
        self.assertFalse(result["ok"])

    def test_emergency_stop_blocks_and_clears_pending(self):
        self.ctl.request_move(0.2, 0.0, 0.1, 0.1)
        self.ctl.emergency_stop()
        self.assertEqual(self.ctl.pending_token(), "")
        result = self.ctl.request_move(0.3, 0.0, 0.1, 0.1)
        self.assertFalse(result["ok"])
        self.assertIn("Emergency stop", result["error"])

    def test_confirm_without_request_is_refused(self):
        reply = self.ctl.confirm_move()
        self.assertIn("No pending robot move", reply)

    def test_expired_request_is_refused(self):
        self.ctl.request_move(0.2, 0.0, 0.1, 0.1)
        token = self.ctl.pending_token()
        self.ctl._pending[token].expires = 0
        reply = self.ctl.confirm_move()
        self.assertIn("No pending robot move", reply)

    def test_reset_estop_needs_admin_or_approval(self):
        self.ctl.emergency_stop()
        refused = self.ctl.reset_estop()
        self.assertIn("admin approval", refused)
        self.assertTrue(self.ctl.adapter.state().estop)
        self.ctl.set_permission("admin", approved=True)
        allowed = self.ctl.reset_estop()
        self.assertIn("reset", allowed.lower())
        self.assertFalse(self.ctl.adapter.state().estop)

    def test_admin_escalation_needs_approval(self):
        reply = self.ctl.set_permission("admin")
        self.assertIn("local approval", reply)
        self.assertEqual(self.ctl.permission, "user")
        self.ctl.set_permission("admin", approved=True)
        self.assertEqual(self.ctl.permission, "admin")

    def test_remote_source_cannot_request_or_confirm(self):
        self.ctl.request_move(0.2, 0.0, 0.1, 0.1)
        token = core.set_command_source("phone")
        try:
            blocked = self.ctl.request_move(0.3, 0.0, 0.1, 0.1)
            self.assertFalse(blocked["ok"])
            self.assertIn("Remote", blocked["error"])
            self.assertIn("Remote", self.ctl.confirm_move())
        finally:
            core.reset_command_source(token)

    def test_stop_clears_pending(self):
        self.ctl.request_move(0.2, 0.0, 0.1, 0.1)
        reply = self.ctl.stop()
        self.assertIn("simulation", reply.lower())
        self.assertEqual(self.ctl.pending_token(), "")


class ToolBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.ctl = robotics.reset_controller()
        self.ctl.adapter.connect()

    def test_tool_status_says_simulation(self):
        self.assertIn("SIMULATED", robotics.robot_operation("status"))

    def test_tool_can_request_but_not_confirm(self):
        reply = robotics.robot_operation("move", x=0.2, y=0.1, z=0.3, speed=0.1)
        self.assertIn("Nothing moved yet", reply)
        blocked = robotics.robot_operation("confirm")
        self.assertIn("local user's confirmation", blocked)
        self.assertEqual(self.ctl.status()["state"]["position"],
                         {"x": 0.0, "y": 0.0, "z": 0.0})

    def test_tool_cannot_change_permission_or_reset_estop(self):
        self.assertIn("not available", robotics.robot_operation("permission"))
        self.assertIn("not available", robotics.robot_operation("reset_estop"))


class CommandHookTests(unittest.TestCase):
    def setUp(self):
        self.ctl = robotics.reset_controller()
        self.ctl.adapter.connect()
        self.said: list[str] = []

    def _hook(self, text):
        with mock.patch.object(core, "say_lang",
                               lambda *a, **k: self.said.append(a[0] if a else "")):
            return robotics.command_hook(text)

    def test_status_phrase(self):
        self.assertTrue(self._hook("robot status"))
        self.assertIn("SIMULATED", self.said[-1])

    def test_only_robot_phrases_are_handled(self):
        self.assertFalse(self._hook("open chrome"))
        self.assertFalse(self._hook("stop music"))

    def test_voice_move_then_confirm(self):
        self.assertTrue(self._hook("robot move to 0.2 0.1 0.3 at 0.1"))
        self.assertIn("Nothing moved yet", self.said[-1])
        self.assertTrue(self._hook("confirm robot move"))
        self.assertIn("SIMULATION ONLY", self.said[-1])

    def test_robot_stop_phrase(self):
        self.assertTrue(self._hook("robot ko roko"))
        self.assertIn("emergency stop", self.said[-1].lower())

    def test_cancel_phrase(self):
        self._hook("robot move to 0.2 0.1 0.3")
        self.assertTrue(self._hook("cancel robot move"))
        self.assertEqual(self.ctl.pending_token(), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
