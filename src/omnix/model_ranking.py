"""Local availability evidence for discovered models, never answer quality."""
from __future__ import annotations

import math
from typing import Any


def evidence_rank(row: dict[str, Any]) -> tuple[int, float, float]:
    """Prefer successful probes, then reliability and measured latency.

    Unknown evidence sorts below a successful probe. Stable callers retain
    their configured order for ties. Invalid telemetry supplies no evidence.
    """
    if not isinstance(row, dict):
        row = {}

    def number(key: str, default: float = 0) -> float:
        value = row.get(key)
        return float(value) if type(value) in (int, float) and math.isfinite(value) and value >= 0 else default

    tested = number("tested") > 0
    available = tested and number("available") > 0
    successes = number("successes")
    failures = sum(number(key) for key in ("timeouts", "auth_failures", "rate_limits", "provider_errors"))
    ratio = successes / (successes + failures) if successes + failures else 0.0
    latency = number("p95_latency_ms", float("inf"))
    return int(available), ratio if available else 0.0, -latency if available else 0.0
