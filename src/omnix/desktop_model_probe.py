"""Owner-initiated, bounded tool capability check for the configured gateway."""
from dataclasses import replace
from threading import Lock

from .config import Settings
from .discovery import _valid_model_id
from .model_probe import ModelProbe
from .model_probe_scope import gateway_probe_scope
from .providers import ProviderError
from .store import Store

_probe_lock = Lock()


def review_tool_probe(settings: Settings, store: Store, body: dict) -> dict:
    if (not isinstance(body, dict) or set(body) != {"model", "confirmed", "scope"}
            or body.get("confirmed") is not True or not _valid_model_id(body.get("model"))):
        raise ValueError("An exact model and explicit probe confirmation are required")
    if settings.provider != "omniroute" or settings.mode != "FREE" or settings.allow_paid is not False:
        raise ValueError("Tool probes require the configured gateway in Strict Free mode with paid use disabled")
    scope = gateway_probe_scope(settings)
    if scope is None or body.get("scope") != scope:
        raise ValueError("The configured gateway changed. Refresh models and review the destination again")
    if not _probe_lock.acquire(blocking=False):
        raise ValueError("Another model probe is already running")
    try:
        # A timed-out completion may already have been accepted by the gateway.
        # Never replay an owner-confirmed probe automatically.
        bounded = replace(settings, retry_limit=0,
                          provider_request_timeout_seconds=min(20, max(1, int(settings.provider_request_timeout_seconds))))
        probe = ModelProbe(bounded, store)
        catalogue = probe.discover()
        matches = [row for row in catalogue.free_models if row.get("id") == body["model"]]
        capabilities = matches[0].get("capabilities") if len(matches) == 1 else None
        if not catalogue.reachable or not isinstance(capabilities, dict) or capabilities.get("tool_calling") is not True:
            raise ValueError("The gateway did not verify this free model's tool capability; no inference was sent")
        result = probe.probe(matches[0], tool=True)
        # No returned tool call is executed. Only bounded, non-sensitive evidence is exposed.
        return {"model": result["model"], "available": result["available"],
                "tool_verified": result["tool_verified"],
                "input_tokens": result["input_tokens"] if result.get("usage_reported") is True else None,
                "output_tokens": result["output_tokens"] if result.get("usage_reported") is True else None,
                "latency_ms": round(result["latency_ms"], 1),
                "error": result.get("last_error")}
    except ProviderError:
        raise ValueError("The gateway could not complete the bounded tool probe") from None
    finally:
        _probe_lock.release()
