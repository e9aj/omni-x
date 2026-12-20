from dataclasses import replace

import pytest

from omnix.config import Settings
from omnix.discovery import Discovery
from omnix.gateway_admission_review import review_gateway_admission


def catalogue(rows=(), *, reachable=True, auth=False):
    return Discovery("fixture", reachable, auth, list(rows), [])


def test_review_uses_only_supplied_catalogue_and_distinguishes_saved_evidence(monkeypatch):
    monkeypatch.setattr("omnix.discovery.discover_omniroute", lambda *_: pytest.fail("unexpected discovery"))
    settings = Settings(provider="omniroute", model="chosen", free_models=["chosen"])
    rows = [{"id": "chosen", "pricing": {"prompt": "0", "completion": "0"}},
            {"id": "alternate", "free": True}, {"id": "paid", "free": True, "pricing": {"prompt": "1"}},
            {"id": "duplicate", "free": True}, {"id": "duplicate", "free": True}]
    result = review_gateway_admission(settings, catalogue(rows))
    assert result == {"provider": "omniroute", "selected": "chosen", "saved_free": True,
                      "status": "advertised_free", "alternatives": ["alternate"],
                      "alternatives_truncated": False, "inference_requested": False}
    result = review_gateway_admission(replace(settings, model="paid"), catalogue(rows))
    assert result["status"] == "zero_price_unverified" and result["saved_free"] is False
    assert review_gateway_admission(replace(settings, model="duplicate"), catalogue(rows))["status"] == "ambiguous"
    assert review_gateway_admission(replace(settings, model="missing"), catalogue(rows))["status"] == "not_listed"


@pytest.mark.parametrize(("reachable", "auth", "expected"), [
    (False, True, "authentication_required"), (False, False, "unavailable"),
])
def test_unavailable_never_claims_free(reachable, auth, expected):
    result = review_gateway_admission(Settings(provider="omniroute", model="chosen", free_models=["chosen"]),
                                      catalogue([{"id": "chosen", "free": True}], reachable=reachable, auth=auth))
    assert result["status"] == expected and result["alternatives"] == []


def test_review_bounds_alternatives_and_rejects_other_providers():
    settings = Settings(provider="omniroute", model=" bad")
    rows = [{"id": f"model-{i:02}", "free": True} for i in range(30)]
    rows.append({"id": "bad\nname", "free": True})
    result = review_gateway_admission(settings, catalogue(rows))
    assert result["selected"] == "" and result["status"] == "no_selection"
    assert result["alternatives"] == [f"model-{i:02}" for i in range(20)]
    assert result["alternatives_truncated"] is True
    with pytest.raises(ValueError):
        review_gateway_admission(replace(settings, provider="nvidia"), catalogue(rows))
