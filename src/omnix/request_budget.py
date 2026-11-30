"""Thread-safe conservative allowance for a single execution owner.

This counts provider attempts, not tokens or money. A reservation is consumed
before an attempt and is never refunded on error because the remote provider
may have processed a request even if its response was lost.
"""
from __future__ import annotations

import threading


class RequestBudget:
    def __init__(self, limit: int):
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("request budget must be an integer between 1 and 1000")
        self._remaining = limit
        self._lock = threading.Lock()

    def reserve(self) -> bool:
        with self._lock:
            if self._remaining == 0:
                return False
            self._remaining -= 1
            return True

    @property
    def remaining(self) -> int:
        with self._lock:
            return self._remaining
