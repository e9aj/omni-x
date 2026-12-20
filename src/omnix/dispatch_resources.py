"""Bound queue concurrency under host memory pressure without blocking all work."""
from __future__ import annotations

import os
import time
from collections.abc import Callable

SAMPLE_SECONDS = 2.0


def memory_load_percent() -> float | None:
    """Read aggregate physical memory only. Unavailable metrics leave normal scheduling."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [("length", wintypes.DWORD), ("load", wintypes.DWORD),
                            ("total_phys", ctypes.c_ulonglong), ("avail_phys", ctypes.c_ulonglong),
                            ("total_page", ctypes.c_ulonglong), ("avail_page", ctypes.c_ulonglong),
                            ("total_virtual", ctypes.c_ulonglong), ("avail_virtual", ctypes.c_ulonglong),
                            ("avail_extended", ctypes.c_ulonglong)]

            status = MemoryStatus()
            status.length = ctypes.sizeof(status)
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MemoryStatus)]
            kernel.GlobalMemoryStatusEx.restype = wintypes.BOOL
            if not kernel.GlobalMemoryStatusEx(ctypes.byref(status)) or not status.total_phys:
                return None
            load = 100 * (1 - status.avail_phys / status.total_phys)
        elif os.name == "posix" and os.path.isfile("/proc/meminfo"):
            with open("/proc/meminfo", encoding="ascii") as stream:
                values = {}
                for line in stream.read(8192).splitlines():
                    key, _, value = line.partition(":")
                    if key in {"MemTotal", "MemAvailable"}:
                        values[key] = int(value.split()[0])
            if not values.get("MemTotal") or "MemAvailable" not in values:
                return None
            load = 100 * (1 - values["MemAvailable"] / values["MemTotal"])
        else:
            return None
        return load if 0 <= load <= 100 else None
    except (OSError, ValueError, IndexError, AttributeError):
        return None


class DispatchResources:
    """Sample at most every two seconds and use hysteresis to avoid oscillation."""

    def __init__(self, sample: Callable[[], float | None] = memory_load_percent,
                 clock: Callable[[], float] = time.monotonic):
        self._sample, self._clock = sample, clock
        self._next_sample = float("-inf")
        self._pressure = False

    def capacity(self, maximum: int) -> int:
        if maximum <= 1:
            return maximum
        now = self._clock()
        if now >= self._next_sample:
            try:
                load = self._sample()
            except Exception:
                # Optional telemetry must never stop the durable worker.
                load = None
            self._next_sample = now + SAMPLE_SECONDS
            if type(load) not in (int, float) or not 0 <= load <= 100:
                self._pressure = False
            elif self._pressure:
                self._pressure = load > 85
            else:
                self._pressure = load >= 90
        # At least one job can always progress. Existing work is never stopped.
        return max(1, maximum // 2) if self._pressure else maximum
