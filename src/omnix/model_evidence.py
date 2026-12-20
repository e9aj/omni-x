"""Expose a small, non-sensitive view of locally recorded model probes."""
from __future__ import annotations

import math
from typing import Any


def model_probe_evidence(row: Any) -> dict[str, Any] | None:
    if not isinstance(row, dict) or not row.get("tested"):
        return None

    def number(key: str) -> float | None:
        value = row.get(key)
        return float(value) if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None

    successes = number("successes")
    failures = [number(key) for key in ("timeouts", "auth_failures", "rate_limits", "provider_errors")]
    complete = successes is not None and all(value is not None for value in failures)
    return {
        "available": row.get("available") == 1,
        "tool_verified": row.get("tool_probe_verified") == 1,
        "successes": successes,
        "failures": sum(failures) if complete else None,
        "p95_latency_ms": number("p95_latency_ms"),
        "updated": number("updated"),
    }
