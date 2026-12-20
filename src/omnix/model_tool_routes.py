"""Shared, local-only ordering and capability checks for tool requests."""
from .providers import supports_tool_calling


def tool_probe_state(route, health):
    if not supports_tool_calling(route.provider, route.model):
        return "unsupported"
    if route.provider != "omniroute":
        return "unverified"
    row = health.get(route.model, {}) if isinstance(health, dict) else {}
    if not isinstance(row, dict):
        return "unverified"
    tested = type(row.get("tested")) in (int, float) and row["tested"] > 0
    available = type(row.get("available")) in (int, float) and row["available"] > 0
    verified = type(row.get("tool_verified")) in (int, float) and row["tool_verified"] > 0
    if not tested:
        return "unverified"
    return "verified" if available and verified else "probe_rejected"


def ordered_tool_routes(routes, health, *, prefer_verified):
    """Preserve configured order within tiers; do not infer capability from text health."""
    routes = list(routes)
    if prefer_verified:
        return sorted(routes, key=lambda route: tool_probe_state(route, health) != "verified")
    return routes
