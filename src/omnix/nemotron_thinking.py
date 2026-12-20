"""Explicit local-only vLLM thinking control, bound to a reviewed route."""
from .nemotron_endpoint import DEFAULT_NEMOTRON_ENDPOINT, local_nemotron_wire_model, validate_nemotron_endpoint


def local_thinking_kwargs(settings) -> dict:
    mode = settings.nemotron_local_thinking
    endpoint = settings.nemotron_local_thinking_endpoint
    model = settings.nemotron_local_thinking_model
    if not all(isinstance(value, str) for value in (mode, endpoint, model)):
        raise ValueError("local Nemotron thinking binding is invalid")
    if mode == "default":
        if endpoint or model:
            raise ValueError("local Nemotron thinking binding is invalid")
        return {}
    if mode not in {"on", "off"}:
        raise ValueError("local Nemotron thinking setting is invalid")
    configured = settings.nemotron_local_endpoint or (settings.base_url if settings.provider == "nemotron-local" else "") or DEFAULT_NEMOTRON_ENDPOINT
    if validate_nemotron_endpoint(endpoint) != configured or model != local_nemotron_wire_model(settings):
        raise ValueError("local Nemotron thinking belongs to a different endpoint or model")
    return {"chat_template_kwargs": {"enable_thinking": mode == "on"}}


def clear_local_thinking(settings) -> None:
    settings.nemotron_local_thinking = "default"
    settings.nemotron_local_thinking_endpoint = ""
    settings.nemotron_local_thinking_model = ""
