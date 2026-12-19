from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse
from dataclasses import dataclass
from typing import Any

from .config import Settings
from .secrets import get_secret


@dataclass
class Discovery:
    gateway: str
    reachable: bool
    auth_required: bool
    models: list[dict[str, Any]]
    free_models: list[dict[str, Any]]
    latency_ms: float | None = None
    error: str | None = None


def _is_explicitly_free(model: dict[str, Any]) -> bool:
    if model.get("free") is False or model.get("isFree") is False:
        return False
    pricing = model.get("pricing")
    if pricing is not None and not isinstance(pricing, dict):
        return False
    if pricing:
        # Conflicting or incomplete pricing must never become free through an
        # empty all() check or a free-looking identifier.
        try:
            prices = [Decimal(str(value)) for value in pricing.values() if not isinstance(value, bool)]
        except (InvalidOperation, ValueError):
            return False
        if len(prices) != len(pricing) or any(not price.is_finite() or price != 0 for price in prices):
            return False
        if {"prompt", "completion"} <= pricing.keys() or {"input", "output"} <= pricing.keys():
            return True
        return False
    if model.get("free") is True or model.get("isFree") is True:
        return True
    # A model name alone cannot establish the configured gateway's pricing.
    return False


def discover_omniroute(settings: Settings) -> Discovery:
    base = (settings.base_url or "http://127.0.0.1:20128/v1").rstrip("/")
    url = base + "/models"
    key = get_secret("OMNIROUTE_API_KEY")
    headers = {"User-Agent": "OMNI-X", "Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    started = time.perf_counter()
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or (parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "localhost", "::1"}):
            raise ValueError("gateway URL must be HTTPS or authenticated loopback HTTP")
        with urllib.request.urlopen(request, timeout=min(getattr(settings, "provider_request_timeout_seconds", settings.request_timeout_seconds), 10)) as response:  # nosec B310
            payload = json.loads(response.read())
        models = payload.get("data", []) if isinstance(payload, dict) else []
        free = [model for model in models if isinstance(model, dict) and _is_explicitly_free(model)]
        return Discovery(base, True, False, models, free, (time.perf_counter() - started) * 1000)
    except urllib.error.HTTPError as exc:
        return Discovery(base, False, exc.code in {401, 403}, [], [], (time.perf_counter() - started) * 1000, f"HTTP {exc.code}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return Discovery(base, False, False, [], [], (time.perf_counter() - started) * 1000, str(exc))


def selected_free_models(settings: Settings, selected: str) -> list[str]:
    """Refresh the gateway's advertised free catalogue for an explicit selection."""
    if settings.provider != "omniroute":
        raise ValueError("free model selection requires the configured OmniRoute gateway")
    discovery = discover_omniroute(settings)
    if not discovery.reachable:
        raise ValueError("The gateway's free model catalogue could not be verified")
    models = list(dict.fromkeys(item["id"] for item in discovery.free_models
                                if isinstance(item, dict) and isinstance(item.get("id"), str)
                                and 0 < len(item["id"]) <= 200 and item["id"] == item["id"].strip()))
    if selected not in models:
        raise ValueError("The selected model is not advertised as free by this gateway")
    return models


def choose_free_model(discovery: Discovery, task: str = "general") -> dict[str, Any] | None:
    if not discovery.free_models:
        return None
    terms = set(task.lower().split())
    def score(model: dict[str, Any]) -> tuple[int, int]:
        model_id = str(model.get("id", "")).lower()
        capabilities = model.get("capabilities") or {}
        capability_score = sum(2 for word in terms if word in model_id)
        if capabilities.get("tool_calling"):
            capability_score += 5
        if capabilities.get("reasoning"):
            capability_score += 1
        if "code" in terms and capabilities.get("tool_calling"):
            capability_score += 3
        context = int(model.get("context_length", 0) or 0)
        return capability_score, context
    return max(discovery.free_models, key=score)
