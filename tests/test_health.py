"""Health snapshot tests.

The default snapshot is local-only: no network, no Gemini, no real sockets.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import core, health


class HealthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="jarvis-health-")
        self.old_cfg = core.CONFIG_FILE
        self.old_data = core.DATA_DIR
        core.CONFIG_FILE = str(Path(self.tmp.name) / "config.json")
        core.DATA_DIR = str(Path(self.tmp.name) / "data")

    def tearDown(self):
        core.CONFIG_FILE = self.old_cfg
        core.DATA_DIR = self.old_data
        self.tmp.cleanup()

    def test_snapshot_has_expected_local_checks(self):
        result = health.snapshot()
        names = {c["name"] for c in result["checks"]}
        for name in ("Python", "Memory", "Disk", "PC sensors", "External sensors",
                     "Audio", "Voice lock", "Quick shutdown", "Critical approval",
                     "Device Link", "Robotics", "Core packages"):
            self.assertIn(name, names)
        self.assertIn("score", result)

    def test_quick_shutdown_on_is_warn_not_fail(self):
        core.save_config({"quick_shutdown": True})
        result = health.snapshot()
        check = next(c for c in result["checks"] if c["name"] == "Quick shutdown")
        self.assertEqual(check["status"], "WARN")

    def test_device_link_plain_http_running_is_warn(self):
        fake = {"running": True, "tls": False, "port": 8766, "scheme": "http"}
        with mock.patch("jarvis_core.device_link.status_info", return_value=fake):
            result = health.snapshot()
        check = next(c for c in result["checks"] if c["name"] == "Device Link")
        self.assertEqual(check["status"], "WARN")
        self.assertIn("plain HTTP", check["detail"])

    def test_report_renders(self):
        text = health.report(health.snapshot())
        self.assertIn("Health score", text)
        self.assertIn("[", text)

    def test_health_operation_unknown(self):
        self.assertIn("Unknown health action", health.health_operation("bogus"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
