"""Explain Strict Free catalogue admission without making an inference request."""
from __future__ import annotations

from collections import Counter

from . import discovery
from .config import Settings


def review_gateway_admission(settings: Settings, catalogue: discovery.Discovery) -> dict:
    if settings.provider != "omniroute":
        raise ValueError("Select the configured OmniRoute gateway first.")
    selected = settings.model
    valid_selection = discovery._valid_model_id(selected)
    result = {"provider": "omniroute", "selected": selected if valid_selection else "",
              "saved_free": valid_selection and selected in settings.free_models,
              "status": "unavailable", "alternatives": [], "alternatives_truncated": False,
              "inference_requested": False}
    # Reuse the existing discovery response. This review never makes a request.
    # A catalogue claim is not a guarantee of account billing.
    if not catalogue.reachable:
        result["status"] = "authentication_required" if catalogue.auth_required else "unavailable"
        return result
    counts = Counter(row["id"] for row in catalogue.models if isinstance(row, dict)
                     and discovery._valid_model_id(row.get("id")))
    free = discovery._verified_free_catalogue(catalogue.models)
    if not valid_selection:
        result["status"] = "no_selection"
    elif counts[selected] == 0:
        result["status"] = "not_listed"
    elif counts[selected] > 1:
        result["status"] = "ambiguous"
    elif not any(row["id"] == selected for row in free):
        result["status"] = "zero_price_unverified"
    else:
        result["status"] = "advertised_free"
    alternatives = sorted(row["id"] for row in free if row["id"] != selected)
    result["alternatives"] = alternatives[:20]
    result["alternatives_truncated"] = len(alternatives) > 20
    return result
