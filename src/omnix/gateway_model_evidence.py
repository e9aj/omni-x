"""Bounded, gateway-scoped model probe aggregates. Legacy rows are never attributed."""
from __future__ import annotations

import json
import math
import re
from .discovery import _valid_model_id

SCOPE = re.compile(r"[a-f0-9]{64}\Z")
COUNTERS = ("successes", "timeouts", "auth_failures", "rate_limits", "provider_errors", "tool_successes", "tool_failures", "input_tokens", "output_tokens")


def valid_scope(value):
    return isinstance(value, str) and SCOPE.fullmatch(value) is not None


def merge_gateway_probe(previous: dict, result: dict, now: float) -> dict:
    """Aggregate only allowlisted measurements from one exact gateway/model pair."""
    scope, model = result.get("gateway_scope"), result.get("model")
    if not valid_scope(scope) or not _valid_model_id(model):
        raise ValueError("Invalid gateway model evidence")
    if previous and (previous.get("gateway_scope") != scope or previous.get("model") != model):
        raise ValueError("Gateway model evidence binding changed")
    latency = result.get("latency_ms", 0)
    if type(latency) not in (int, float) or not math.isfinite(latency) or not 0 <= latency <= 86_400_000:
        raise ValueError("Invalid gateway probe latency")
    counts = {}
    for key in COUNTERS:
        value = result.get(key, 0)
        old = previous.get(key, 0)
        if type(value) is not int or not 0 <= value <= 1_000_000_000 or type(old) is not int or old < 0:
            raise ValueError("Invalid gateway probe count")
        counts[key] = min(old + value, 10**15)
    samples = previous.get("latency_samples", [])
    if (not isinstance(samples, list) or len(samples) > 100 or any(type(x) not in (int, float) or
            not math.isfinite(x) or not 0 <= x <= 86_400_000 for x in samples)):
        raise ValueError("Invalid gateway probe samples")
    samples = [*samples, float(latency)][-100:]
    ordered = sorted(samples)
    tool_failed = result.get("tool_failures", 0) > 0
    tool_verified = result.get("available") is True and result.get("tool_verified") is True and result.get("tool_probe_scope") == scope
    return {"gateway_scope": scope, "model": model, "tested": 1, "free": int(result.get("free") is True),
            "available": int(result.get("available") is True), "tool_verified": int(not tool_failed and (tool_verified or previous.get("tool_verified") == 1)),
            "tool_probe_verified": int(not tool_failed and (tool_verified or previous.get("tool_probe_verified") == 1)),
            "tool_probe_scope": scope if not tool_failed and (tool_verified or previous.get("tool_probe_verified") == 1) else None,
            "declared_tool_calling": int(result.get("declared_tool_calling") is True), **counts,
            "latency_samples": samples, "avg_latency_ms": sum(samples) / len(samples),
            "p50_latency_ms": ordered[len(ordered) // 2], "p95_latency_ms": ordered[math.ceil(len(ordered) * .95) - 1],
            "updated": now}


def decode_gateway_probe(raw, scope, model):
    """Reject malformed or mismatched stored evidence without granting capability."""
    try:
        if not isinstance(raw, str) or len(raw) > 16_000:
            return None
        row = json.loads(raw)
        if not isinstance(row, dict) or row.get("gateway_scope") != scope or row.get("model") != model:
            return None
        keys = {"gateway_scope", "model", "tested", "free", "available", "tool_verified", "tool_probe_verified",
                "tool_probe_scope", "declared_tool_calling", "latency_samples", "avg_latency_ms",
                "p50_latency_ms", "p95_latency_ms", "updated", *COUNTERS}
        if set(row) != keys or not valid_scope(scope) or not _valid_model_id(model):
            return None
        # Revalidate the stored measurements and allowlisted shape through the same merger.
        samples = row.get("latency_samples")
        if not isinstance(samples, list) or not samples or len(samples) > 100:
            return None
        if any(type(x) not in (int, float) or not math.isfinite(x) or not 0 <= x <= 86_400_000 for x in samples):
            return None
        if any(type(row.get(k)) is not int or not 0 <= row[k] <= 10**15 for k in COUNTERS):
            return None
        flags = ("tested", "available", "free", "tool_probe_verified", "tool_verified", "declared_tool_calling")
        if (any(type(row.get(k)) is not int or row[k] not in (0, 1) for k in flags) or row["tested"] != 1
                or any(type(row.get(k)) not in (int, float) or not math.isfinite(row[k]) or row[k] < 0
                       for k in ("avg_latency_ms", "p50_latency_ms", "p95_latency_ms", "updated"))
                or row.get("tool_probe_scope") != (scope if row["tool_probe_verified"] else None)
                or row["tool_verified"] != row["tool_probe_verified"]):
            return None
        ordered = sorted(samples)
        if (row["avg_latency_ms"] != sum(samples) / len(samples) or row["p50_latency_ms"] != ordered[len(ordered) // 2]
                or row["p95_latency_ms"] != ordered[math.ceil(len(ordered) * .95) - 1]):
            return None
        return row
    except (ValueError, TypeError, OverflowError):
        return None
