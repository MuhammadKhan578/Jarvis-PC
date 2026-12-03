"""Tests for the in-memory attempt limiter."""
from __future__ import annotations

import unittest

from jarvis_core.rate_limit import AttemptLimiter


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class LimiterTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.limiter = AttemptLimiter(max_failures=3, window=10, block=30,
                                      clock=self.clock)

    def test_no_block_below_limit(self):
        self.assertEqual(self.limiter.fail("ip"), 0)
        self.assertEqual(self.limiter.fail("ip"), 0)
        self.assertFalse(self.limiter.is_blocked("ip"))

    def test_limit_triggers_block(self):
        for _ in range(2):
            self.limiter.fail("ip")
        self.assertEqual(self.limiter.fail("ip"), 30)
        self.assertTrue(self.limiter.is_blocked("ip"))
        self.assertEqual(self.limiter.blocked_for("ip"), 30)

    def test_block_expires(self):
        for _ in range(3):
            self.limiter.fail("ip")
        self.clock.advance(29)
        self.assertTrue(self.limiter.is_blocked("ip"))
        self.clock.advance(2)
        self.assertFalse(self.limiter.is_blocked("ip"))
        self.assertEqual(self.limiter.fail("ip"), 0)

    def test_window_resets_old_failures(self):
        self.limiter.fail("ip")
        self.limiter.fail("ip")
        self.clock.advance(11)
        self.limiter.fail("ip")
        self.assertFalse(self.limiter.is_blocked("ip"))

    def test_success_clears_failures(self):
        self.limiter.fail("ip")
        self.limiter.fail("ip")
        self.limiter.success("ip")
        self.limiter.fail("ip")
        self.assertFalse(self.limiter.is_blocked("ip"))

    def test_keys_are_isolated(self):
        for _ in range(3):
            self.limiter.fail("bad")
        self.assertTrue(self.limiter.is_blocked("bad"))
        self.assertFalse(self.limiter.is_blocked("good"))

    def test_reset_clears_everything(self):
        for _ in range(3):
            self.limiter.fail("ip")
        self.limiter.reset()
        self.assertFalse(self.limiter.is_blocked("ip"))

    def test_snapshot_reports_state(self):
        self.limiter.fail("ip")
        snap = self.limiter.snapshot("ip")
        self.assertEqual(snap["failures"], 1)
        self.assertIn("blocked_for", snap)

    def test_empty_key_is_handled(self):
        self.assertFalse(self.limiter.is_blocked(""))
        self.assertEqual(self.limiter.fail(""), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
