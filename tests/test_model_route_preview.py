import pytest

from omnix.config import Settings
from omnix.model_route_preview import preview_model_routes
from omnix.routing import Router
from omnix.providers import ProviderError
from omnix.model_probe_scope import gateway_probe_scope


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


def test_preview_marks_nemotron_free_endpoint_disabled():
    settings = Settings(provider="openrouter", model="nvidia/nemotron-3-ultra-550b-a55b:free", mode="FREE")
    assert preview_model_routes(settings, {})["routes"][0]["policy"] == "hosted_disabled"


def test_preview_bounds_routes_and_reports_empty_failed_catalogue():
    settings = Settings(provider="omniroute", model="m0", mode="FREE", free_models=[f"m{i}" for i in range(8)])
    result = preview_model_routes(settings, {})
    assert len(result["routes"]) == 5 and result["truncated"]
    failed = {model: {"tested": 1, "available": 0} for model in settings.free_models}
    assert preview_model_routes(settings, failed)["routes"] == []


def test_tool_preview_matches_runtime_order_and_rechecks_evidence(monkeypatch):
    settings = Settings(provider="omniroute", model="first", mode="FREE", free_models=["first", "verified", "other"])
    scope = gateway_probe_scope(settings)
    health = {"first": {"tested": 1, "available": 1, "tool_verified": 0, "tool_probe_scope": scope},
              "verified": {"tested": 1, "available": 1, "tool_verified": 1, "tool_probe_verified": 1, "tool_probe_scope": scope}}
    monkeypatch.setattr("omnix.routing.ModelClient", lambda *_: pytest.fail("provider called"))
    monkeypatch.setattr("omnix.routing.get_secret", lambda *_: pytest.fail("credential read"))
    preview = preview_model_routes(settings, health)
    assert [r["model"] for r in preview["routes"]][0] == "first"
    assert [(r["model"], r["tool_probe"]) for r in preview["tool_routes"]] == [
        ("verified", "verified"), ("first", "probe_rejected"), ("other", "unverified")]
    calls = []
    class FixtureClient:
        def __init__(self, selected):
            calls.append(selected.model)
        def complete(self, *_args):
            return {"choices": [{"message": {"content": "fixture"}}]}
    monkeypatch.setattr("omnix.routing.ModelClient", FixtureClient)
    router = Router(settings, model_health_provider=lambda: health)
    _, route = router.complete([{"role": "user", "content": "fixture"}], tools=[{"type": "function"}])
    assert route.model == "verified" and calls == ["verified"]
    # The preview is not an authorisation. A changed probe is checked at dispatch.
    health["verified"]["tool_verified"] = 0
    health["verified"]["tool_probe_verified"] = 0
    health["other"] = {"tested": 1, "available": 1, "tool_verified": 0}
    with pytest.raises(ProviderError, match="tool calling is not verified"):
        router.complete([{"role": "user", "content": "fixture"}], tools=[{"type": "function"}])
    assert calls == ["verified"]


def test_disabled_tool_provider_is_visible_but_never_enabled():
    result = preview_model_routes(Settings(provider="nemotron-local", model="fixture", mode="SMART"), {})
    assert result["tool_routes"][0]["tool_probe"] == "unsupported"
