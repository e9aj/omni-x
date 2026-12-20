"""Present NVIDIA catalogue claims separately from local deployment metadata."""

from typing import Any

from .providers import NVIDIA_NEMOTRON_MODEL


def catalogue_models(provider: str, discovered: list[dict[str, Any]], *, local_model: str = NVIDIA_NEMOTRON_MODEL) -> list[dict[str, Any]]:
    """Return bounded display metadata; catalogue claims never establish price or access.

    A local service may serve a smaller context or disable its reasoning parser.
    Its model ID alone cannot establish the deployment's capabilities.
    """
    local = provider == "nemotron-local"
    models = []
    for item in discovered:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            continue
        ident = item["id"]
        reviewed = ident == (local_model if local else NVIDIA_NEMOTRON_MODEL)
        if local and not reviewed:
            continue
        context = None
        if reviewed:
            # vLLM commonly reports max_model_len; never substitute the
            # model-card maximum for a local deployment's configured limit.
            for key in (("max_model_len", "context_length") if local else ("context_length",)):
                value = item.get(key)
                if type(value) is int and 1 <= value <= 10_000_000:
                    context = value
                    break
            # The published 1M profile is not the configured endpoint limit.
            # Leave missing deployment metadata unknown for hosted routes too.
        owner = item.get("owned_by")
        if not isinstance(owner, str) or not 1 <= len(owner) <= 100 or not owner.isprintable():
            owner = "Local service" if local else "NVIDIA NIM"
        capabilities = ({"function_calling": False, "reasoning": True, "streaming": True,
                         "structured_output": False, "text_input": True, "text_output": True}
                        if reviewed and not local else {})
        if local and ident != NVIDIA_NEMOTRON_MODEL:
            owner = "Owner-declared alias (identity unverified)"
        models.append({"id": NVIDIA_NEMOTRON_MODEL if local else ident, "owned_by": owner, "free": False,
                       "context_length": context, "capabilities": capabilities})
    return models
