import pytest

from omnix.config import Settings
from omnix.model_route_preview import preview_model_routes


def test_preview_uses_local_order_and_never_contacts_a_provider(monkeypatch):
    monkeypatch.setattr("omnix.routing.ModelClient", lambda *_: pytest.fail("provider called"))
    monkeypatch.setattr("omnix.routing.get_secret", lambda *_: pytest.fail("credential read"))
    settings = Settings(provider="omniroute", model="first", mode="SMART", free_models=["first", "second", "third"])
    health = {"first": {"tested": 1, "available": 0, "last_error": "private"},
              "second": {"tested": 1, "available": 1, "successes": 3, "p95_latency_ms": 20}}
    preview = preview_model_routes(settings, health)
    assert preview["read_only"] is True
    assert [(r["model"], r["policy"]) for r in preview["routes"]] == [
        ("second", "local_policy_allows"), ("third", "local_policy_allows")]
    assert preview["routes"][0]["probe"]["successes"] == 3
    assert preview["routes"][1]["probe"] is None
    assert "private" not in str(preview)


@pytest.mark.parametrize(("provider", "mode", "expected"), [
    ("nvidia", "SMART", "hosted_disabled"), ("chatgpt", "SMART", "request_approval_required"),
    ("openai", "FREE", "strict_free_blocked"), ("openai", "SMART", "paid_authorisation_required")])
def test_preview_labels_policy_without_claiming_live_eligibility(provider, mode, expected):
    result = preview_model_routes(Settings(provider=provider, model="example", mode=mode), {})
    assert result["routes"][0]["policy"] == expected


def test_preview_bounds_routes_and_reports_empty_failed_catalogue():
    settings = Settings(provider="omniroute", model="m0", mode="FREE", free_models=[f"m{i}" for i in range(8)])
    result = preview_model_routes(settings, {})
    assert len(result["routes"]) == 5 and result["truncated"]
    failed = {model: {"tested": 1, "available": 0} for model in settings.free_models}
    assert preview_model_routes(settings, failed)["routes"] == []
