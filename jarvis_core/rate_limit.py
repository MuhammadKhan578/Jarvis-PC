"""Small in-memory attempt limiter for local network endpoints.

It slows down repeated wrong pairing codes and wrong Device Link tokens without
adding a dependency.  State is per process and is intentionally not shared
between Jarvis instances.
"""
from __future__ import annotations

import threading
import time


class AttemptLimiter:
    """Block a key after ``max_failures`` failures inside ``window`` seconds."""

    def __init__(self, max_failures: int = 8, window: float = 60.0,
                 block: float = 120.0, clock=None) -> None:
        self.max_failures = max(1, int(max_failures))
        self.window = max(1.0, float(window))
        self.block = max(1.0, float(block))
        self._clock = clock or time.time
        self._lock = threading.Lock()
        self._state: dict[str, dict] = {}

    def _record(self, key: str) -> dict:
        rec = self._state.get(key)
        if rec is None:
            rec = {"failures": 0, "window_start": 0.0, "blocked_until": 0.0}
            self._state[key] = rec
        return rec

    def blocked_for(self, key: str) -> float:
        """Seconds remaining for this key, or 0 when it may try again."""
        key = str(key or "unknown")
        now = self._clock()
        with self._lock:
            rec = self._record(key)
            if rec["blocked_until"]:
                if now < rec["blocked_until"]:
                    return round(rec["blocked_until"] - now, 1)
                rec["blocked_until"] = 0.0
                rec["failures"] = 0
                rec["window_start"] = now
            elif rec["window_start"] and now - rec["window_start"] > self.window:
                rec["failures"] = 0
                rec["window_start"] = now
            return 0.0

    def is_blocked(self, key: str) -> bool:
        return self.blocked_for(key) > 0

    def fail(self, key: str) -> float:
        """Record one failure and return the block time if it just triggered."""
        key = str(key or "unknown")
        now = self._clock()
        with self._lock:
            rec = self._record(key)
            if rec["blocked_until"] and now >= rec["blocked_until"]:
                rec["blocked_until"] = 0.0
                rec["failures"] = 0
                rec["window_start"] = now
            if not rec["window_start"] or now - rec["window_start"] > self.window:
                rec["window_start"] = now
                rec["failures"] = 0
            rec["failures"] += 1
            if rec["failures"] >= self.max_failures:
                rec["blocked_until"] = now + self.block
                rec["failures"] = 0
                rec["window_start"] = now
                return self.block
            return 0.0

    def success(self, key: str) -> None:
        key = str(key or "unknown")
        with self._lock:
            self._state.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._state.clear()

    def snapshot(self, key: str) -> dict:
        key = str(key or "unknown")
        with self._lock:
            rec = dict(self._record(key))
        rec["blocked_for"] = self.blocked_for(key)
        return rec
