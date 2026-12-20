"""Opt-in vLLM final streaming usage, scoped to one local endpoint and model."""
from .nemotron_endpoint import DEFAULT_NEMOTRON_ENDPOINT, local_nemotron_wire_model, validate_nemotron_endpoint


def local_usage_kwargs(settings) -> dict:
    endpoint, model = settings.nemotron_local_usage_endpoint, settings.nemotron_local_usage_model
    if not isinstance(endpoint, str) or not isinstance(model, str):
        raise ValueError("local Nemotron usage binding is invalid")
    if not endpoint and not model:
        return {}
    configured = settings.nemotron_local_endpoint or (settings.base_url if settings.provider == "nemotron-local" else "") or DEFAULT_NEMOTRON_ENDPOINT
    if (not endpoint or not model or validate_nemotron_endpoint(endpoint) != configured
            or model != local_nemotron_wire_model(settings)):
        raise ValueError("local Nemotron usage belongs to a different endpoint or model")
    return {"stream_options": {"include_usage": True}}


def clear_local_usage(settings) -> None:
    settings.nemotron_local_usage_endpoint = ""
    settings.nemotron_local_usage_model = ""
