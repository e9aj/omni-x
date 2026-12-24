"""Read-only text routing preview from saved local policy and probe evidence."""
from __future__ import annotations

import math

from .discovery import _valid_model_id
from .model_evidence import model_probe_evidence
from .providers import PROVIDERS, restricted_hosted_model, verified_zero_price_route
from .routing import Router
from .model_tool_routes import ordered_tool_routes, tool_probe_state
from .model_probe_scope import gateway_probe_scope


def _policy(route, settings):
    free = verified_zero_price_route(route.provider, route.model, settings)
    if route.provider == "nvidia" or restricted_hosted_model(route.provider, route.model):
        return "hosted_disabled"
    if route.provider == "chatgpt":
        return "request_approval_required"
    if settings.mode == "FREE" and not free:
        return "strict_free_blocked"
    if not free and not settings.allow_paid:
        return "paid_authorisation_required"
    return "local_policy_allows"


def _latency_recommendation(routes, health, settings, provider_health):
    """Advisory only. Gateway probe evidence is never a dispatch permission."""
    scope = gateway_probe_scope(settings)
    candidates = []
    for route in routes:
        row = health.get(route["model"])
        if (route["provider"] != "omniroute" or route["policy"] != "local_policy_allows"
                or not scope or not isinstance(row, dict) or row.get("gateway_scope") != scope
                or row.get("model") != route["model"] or row.get("available") != 1):
            continue
        counts = [row.get(key) for key in ("successes", "timeouts", "auth_failures", "rate_limits", "provider_errors")]
        latency = row.get("p95_latency_ms")
        if (any(type(n) is not int or n < 0 for n in counts) or counts[0] < 3
                or type(latency) not in (int, float) or not math.isfinite(latency) or not 0 < latency <= 86_400_000):
            continue
        ratio = counts[0] / sum(counts)
        candidates.append((ratio, -latency, route, counts[0]))
    recommendation = None
    if candidates:
        _, neg_latency, route, successes = max(candidates, key=lambda item: item[:2])
        recommendation = {"provider": route["provider"], "model": route["model"], "probe_p95_ms": -neg_latency,
                          "successful_probes": successes, "basis": "scoped_probe_reliability_then_p95"}
    actual = None
    row = provider_health.get(settings.provider) if isinstance(provider_health, dict) else None
    if isinstance(row, dict):
        latency, updated = row.get("latency_ms"), row.get("updated")
        if (row.get("healthy") == 1 and type(latency) in (int, float) and math.isfinite(latency)
                and 0 < latency <= 86_400_000 and type(updated) in (int, float)
                and math.isfinite(updated) and updated > 0):
            actual = {"provider": settings.provider, "last_success_ms": latency, "updated": updated}
    return recommendation, actual


def preview_model_routes(settings, health: dict, provider_health=None) -> dict:
    """Describe the current route order without resolving credentials or sending requests."""
    health = health if isinstance(health, dict) else {}
    router = Router(settings, model_health_provider=lambda: health)
    routes = []
    for route in router.routes[:5]:
        if route.provider not in PROVIDERS or not _valid_model_id(route.model):
            continue
        policy = _policy(route, settings)
        probe = model_probe_evidence(health.get(route.model), settings) if route.provider == "omniroute" and settings.provider == "omniroute" else None
        routes.append({"provider": route.provider, "model": route.model, "policy": policy, "probe": probe})
    tool_routes = ordered_tool_routes(router.routes, health,
        prefer_verified=settings.mode == "FREE" and settings.provider == "omniroute", settings=settings)
    tools = [{"provider": route.provider, "model": route.model, "policy": _policy(route, settings),
              "tool_probe": tool_probe_state(route, health, settings)}
             for route in tool_routes[:5]
             if route.provider in PROVIDERS and _valid_model_id(route.model)]
    recommendation, actual = _latency_recommendation(routes, health, settings, provider_health)
    return {"read_only": True, "mode": settings.mode, "routes": routes,
            "truncated": len(router.routes) > 5, "tool_routes": tools,
            "latency_recommendation": recommendation, "provider_last_success": actual}
