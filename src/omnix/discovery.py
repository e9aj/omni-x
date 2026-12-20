from __future__ import annotations

import json
from collections import Counter
from decimal import Decimal, InvalidOperation
import time
import unicodedata
from urllib.parse import urlsplit, urlunsplit
from dataclasses import dataclass, replace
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


def as_omniroute_settings(settings: Settings) -> Settings:
    """Never carry another provider's endpoint into gateway credential scope."""
    return replace(settings, provider="omniroute",
                   base_url=settings.base_url if settings.provider == "omniroute" else "")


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


def _valid_model_id(value: Any) -> bool:
    return (isinstance(value, str) and 0 < len(value) <= 200 and value == value.strip()
            and not any(unicodedata.category(char).startswith("C") or unicodedata.category(char) in {"Zl", "Zp"}
                        for char in value))


def _verified_free_catalogue(models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # An identifier with multiple catalogue entries cannot establish which
    # price or capabilities the gateway will use for inference.
    counts = Counter(model["id"] for model in models if _valid_model_id(model.get("id")))
    return [model for model in models if _valid_model_id(model.get("id"))
            and counts[model["id"]] == 1 and _is_explicitly_free(model)]


def discover_omniroute(settings: Settings) -> Discovery:
    settings = as_omniroute_settings(settings)
    base = (settings.base_url or "http://127.0.0.1:20128/v1").rstrip("/")
    started = time.perf_counter()
    try:
        from .pinned_http import PinnedHTTP, PinnedTransportError
        parsed = urlsplit(base)
        if (not parsed.hostname or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment or parsed.scheme not in {"http", "https"}):
            raise ValueError("invalid gateway")
        # HTTP localhost is pinned to the numeric loopback address. Redirects
        # are rejected by the transport before credentials can be forwarded.
        if parsed.scheme == "http" and parsed.hostname == "localhost":
            parsed = parsed._replace(netloc="127.0.0.1" + (f":{parsed.port}" if parsed.port else ""))
        url = urlunsplit(parsed) + "/models"
        transport = PinnedHTTP(url, (parsed.hostname,), min(getattr(settings, "provider_request_timeout_seconds", settings.request_timeout_seconds), 10))
        headers = {"User-Agent": "OMNI-X", "Accept": "application/json"}
        key = get_secret("OMNIROUTE_API_KEY")
        if key:
            headers["Authorization"] = f"Bearer {key}"
        status, raw = transport.request("GET", headers=headers, max_bytes=2_000_000)
        if status != 200:
            return Discovery("configured gateway", False, status in {401, 403}, [], [],
                             (time.perf_counter() - started) * 1000, f"HTTP {status}")
        payload = json.loads(raw)
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list) or len(data) > 5000:
            raise ValueError("invalid catalogue")
        models = [item for item in data if isinstance(item, dict)]
        free = _verified_free_catalogue(models)
        return Discovery(base, True, False, models, free, (time.perf_counter() - started) * 1000)
    except (OSError, ValueError, TypeError, PermissionError, PinnedTransportError):
        return Discovery("configured gateway", False, False, [], [], (time.perf_counter() - started) * 1000,
                         "Gateway discovery failed or the endpoint was not permitted")


def _current_free_catalogue(settings: Settings) -> list[dict[str, Any]]:
    if settings.provider != "omniroute":
        raise ValueError("free model selection requires the configured OmniRoute gateway")
    discovery = discover_omniroute(settings)
    if not discovery.reachable:
        raise ValueError("The gateway's free model catalogue could not be verified")
    return [item for item in discovery.free_models if isinstance(item, dict) and _valid_model_id(item.get("id"))]


def current_free_model(settings: Settings, selected: str) -> dict[str, Any]:
    """Refresh the exact gateway entry before a Strict Free inference."""
    rows = [item for item in _current_free_catalogue(settings) if item["id"] == selected]
    if len(rows) != 1:
        raise ValueError("The selected model is not uniquely advertised as free by this gateway")
    return rows[0]


def current_gateway_model(settings: Settings, selected: str) -> dict[str, Any]:
    """Return one unambiguous current gateway entry for capability checks."""
    if settings.provider != "omniroute" or not _valid_model_id(selected):
        raise ValueError("invalid gateway model selection")
    discovery = discover_omniroute(settings)
    rows = [item for item in discovery.models if isinstance(item, dict) and item.get("id") == selected]
    if not discovery.reachable or len(rows) != 1:
        raise ValueError("gateway model could not be verified")
    return rows[0]


def selected_free_models(settings: Settings, selected: str) -> list[str]:
    """Refresh the gateway's advertised free catalogue for an explicit selection."""
    models = list(dict.fromkeys(item["id"] for item in _current_free_catalogue(settings)))
    if selected not in models:
        raise ValueError("The selected model is not advertised as free by this gateway")
    return models


def choose_free_model(discovery: Discovery, task: str = "general") -> dict[str, Any] | None:
    candidates = [model for model in discovery.free_models if isinstance(model, dict) and _valid_model_id(model.get("id"))]
    if not candidates:
        return None
    terms = set(task.lower().split())
    def score(model: dict[str, Any]) -> tuple[int, int]:
        model_id = str(model.get("id", "")).lower()
        capabilities = model.get("capabilities")
        capabilities = capabilities if isinstance(capabilities, dict) else {}
        capability_score = sum(2 for word in terms if word in model_id)
        if capabilities.get("tool_calling") is True:
            capability_score += 5
        if capabilities.get("reasoning") is True:
            capability_score += 1
        if "code" in terms and capabilities.get("tool_calling") is True:
            capability_score += 3
        context = model.get("context_length")
        context = context if type(context) is int and 0 <= context <= 1_000_000_000 else 0
        return capability_score, context
    return max(candidates, key=score)
