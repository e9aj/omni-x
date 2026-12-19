"""Recheck a bounded execution policy before each provider or tool action."""

from collections.abc import Callable

from .config import Settings


def install_runtime_guards(runtime, effective: Settings, resolve: Callable[[], Settings]) -> None:
    """Install live guards on a runtime built with an immutable policy ceiling.

    The resolver must verify the original route binding and intersect the
    original permissions with current settings. Unavailable policy fails closed.
    """
    def latest() -> Settings | None:
        try:
            settings = resolve()
            return settings if isinstance(settings, Settings) else None
        except (RuntimeError, OSError, TypeError, ValueError):
            return None

    def tool_permitted() -> bool:
        current = latest()
        # A runtime built before a permission reduction may have exposed tools
        # under a more permissive policy. Stop it until the task is reviewed.
        return (current is not None and current.tool_policy in {"ask", "allow"}
                and current.tool_policy == effective.tool_policy)

    def route_permitted(route) -> bool:
        current = latest()
        if current is None or (current.mode, current.allow_paid, current.max_cost_usd) != (
                effective.mode, effective.allow_paid, effective.max_cost_usd):
            return False
        if route.provider == "omniroute" and (current.mode == "FREE" or route.model in effective.free_models):
            return route.model in current.free_models
        return True

    if hasattr(runtime, "tools"):
        runtime.tools.policy_guard = tool_permitted
    if hasattr(runtime, "router"):
        runtime.router.route_guard = route_permitted
