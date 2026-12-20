"""Explicit read-only inspection of a saved loopback Nemotron catalogue."""
from __future__ import annotations

from dataclasses import replace

from .nemotron_endpoint import (DEFAULT_NEMOTRON_ENDPOINT, local_nemotron_wire_model,
                                validate_nemotron_alias, validate_nemotron_endpoint)
from .providers import ModelClient, ProviderError


def review_local_nemotron_catalogue(settings, client_factory=ModelClient) -> dict:
    """Read only model IDs and advertised limits. No inference or credentials."""
    if settings.provider != "nemotron-local" or settings.mode == "FREE":
        raise ValueError("Select local Nemotron outside Strict Free before reviewing its catalogue.")
    endpoint = validate_nemotron_endpoint(settings.nemotron_local_endpoint or settings.base_url or DEFAULT_NEMOTRON_ENDPOINT)
    if settings.base_url and settings.base_url != endpoint:
        raise ValueError("Saved local endpoint settings disagree.")
    requested = local_nemotron_wire_model(settings)
    # An explicit catalogue review makes a single bounded GET through the
    # existing credential-free, no-proxy, no-redirect loopback transport.
    bounded = replace(settings, retry_limit=0, provider_request_timeout_seconds=min(
        10, max(1, settings.provider_request_timeout_seconds)))
    try:
        rows = client_factory(bounded).list_models()
        if not isinstance(rows, list) or len(rows) > 200:
            raise ProviderError("Invalid local catalogue.")
        models, seen, omitted = [], set(), 0
        for row in rows:
            ident = row.get("id") if isinstance(row, dict) else None
            try:
                validate_nemotron_alias(ident)
            except ValueError:
                omitted += 1
                continue
            if ident in seen:
                raise ProviderError("Ambiguous local catalogue.")
            seen.add(ident)
            context = next((row[key] for key in ("max_model_len", "context_length")
                            if type(row.get(key)) is int and 1 <= row[key] <= 10_000_000), None)
            models.append({"id": ident, "context_length": context})
    except (OSError, ProviderError):
        raise ValueError("The saved local catalogue could not be reviewed.") from None
    return {"endpoint": endpoint, "requested_id": requested, "models": models, "omitted": omitted,
            "identity_verified": False, "inference_sent": False}
