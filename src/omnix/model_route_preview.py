"""Read-only text routing preview from saved local policy and probe evidence."""
from __future__ import annotations

from .discovery import _valid_model_id
from .model_evidence import model_probe_evidence
from .providers import PROVIDERS, restricted_hosted_model, verified_zero_price_route
from .routing import Router
from .model_tool_routes import ordered_tool_routes, tool_probe_state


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


def preview_model_routes(settings, health: dict) -> dict:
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
    return {"read_only": True, "mode": settings.mode, "routes": routes,
            "truncated": len(router.routes) > 5, "tool_routes": tools}
