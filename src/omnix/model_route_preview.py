"""Read-only text routing preview from saved local policy and probe evidence."""
from __future__ import annotations

from .discovery import _valid_model_id
from .model_evidence import model_probe_evidence
from .providers import PROVIDERS, verified_zero_price_route
from .routing import Router


def preview_model_routes(settings, health: dict) -> dict:
    """Describe the current route order without resolving credentials or sending requests."""
    health = health if isinstance(health, dict) else {}
    router = Router(settings, model_health_provider=lambda: health)
    routes = []
    for route in router.routes[:5]:
        if route.provider not in PROVIDERS or not _valid_model_id(route.model):
            continue
        free = verified_zero_price_route(route.provider, route.model, settings)
        if route.provider == "nvidia":
            policy = "hosted_disabled"
        elif route.provider == "chatgpt":
            policy = "request_approval_required"
        elif settings.mode == "FREE" and not free:
            policy = "strict_free_blocked"
        elif not free and not settings.allow_paid:
            policy = "paid_authorisation_required"
        else:
            policy = "local_policy_allows"
        probe = model_probe_evidence(health.get(route.model)) if route.provider == "omniroute" and settings.provider == "omniroute" else None
        routes.append({"provider": route.provider, "model": route.model, "policy": policy, "probe": probe})
    return {"read_only": True, "mode": settings.mode, "routes": routes,
            "truncated": len(router.routes) > 5}
