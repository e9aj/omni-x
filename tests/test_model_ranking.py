import math
import pytest

from omnix.config import Settings
from omnix.council import CouncilService
from omnix.model_ranking import evidence_rank
from omnix.routing import Router
from omnix.providers import ProviderError


def test_reliability_not_lifetime_success_count_controls_fallback_and_council():
    health = {
        "busy-free": {"tested": 1, "available": 1, "successes": 100, "timeouts": 100, "p95_latency_ms": 10},
        "steady-free": {"tested": 1, "available": 1, "successes": 3, "p95_latency_ms": 100},
        "unknown-free": {},
    }
    settings = Settings(provider="omniroute", mode="FREE", model="unknown-free", free_models=list(health))
    router = Router(settings, model_health_provider=lambda: health)
    # The explicit choice remains first, and the reliable fallback wins.
    assert [route.model for route in router.routes] == ["unknown-free", "steady-free", "busy-free"]
    assert CouncilService(settings)._rank_discovered(health) == ["steady-free", "busy-free", "unknown-free"]


def test_invalid_telemetry_cannot_improve_evidence():
    assert evidence_rank({"tested": True, "available": 1, "successes": 100})[0] == 0
    assert evidence_rank({"tested": 1, "available": 1, "successes": math.nan,
                          "p95_latency_ms": -1}) == (1, 0.0, -math.inf)
    assert evidence_rank({"tested": 1, "available": 0, "successes": 100})[0] == 0


def test_latency_breaks_equal_reliability_without_mutating_order():
    slow = {"tested": 1, "available": 1, "successes": 1, "p95_latency_ms": 300}
    fast = {**slow, "p95_latency_ms": 100}
    assert evidence_rank(fast) > evidence_rank(slow)


def test_free_omniroute_requires_catalogue_membership_not_a_model_name(monkeypatch):
    monkeypatch.setattr("omnix.routing.ModelClient", lambda *_: pytest.fail("unverified model dispatched"))
    router = Router(Settings(provider="omniroute", model="vendor/paid:free", mode="FREE", free_models=[]))
    with pytest.raises(ProviderError, match="not verified free"):
        router.complete([{"role": "user", "content": "synthetic"}])
    assert not CouncilService(router.settings)._free_route(type("Route", (), {"provider": "omniroute", "model": "vendor/paid:free"})())


def test_smart_mode_does_not_assume_gateway_models_are_free(monkeypatch):
    monkeypatch.setattr("omnix.routing.ModelClient", lambda *_: pytest.fail("unverified model dispatched"))
    router = Router(Settings(provider="omniroute", model="vendor/paid:free", mode="SMART", allow_paid=False))
    router.routes = router.routes[:1]
    with pytest.raises(ProviderError, match="paid-use authorisation"):
        router.complete([{"role": "user", "content": "synthetic"}])


def test_smart_fallbacks_use_only_discovered_gateway_models_and_never_guess_other_providers():
    health = {"selected": {"tested": 1, "available": 0},
              "steady": {"tested": 1, "available": 1, "successes": 2, "p95_latency_ms": 30},
              "unknown": {}}
    settings = Settings(provider="omniroute", model="selected", mode="SMART", allow_paid=True,
                        free_models=["selected", "unknown", "steady"])
    router = Router(settings, model_health_provider=lambda: health)
    assert [(route.provider, route.model) for route in router.routes] == [
        ("omniroute", "steady"), ("omniroute", "unknown")]
    other = Router(Settings(provider="openai", model="provider-specific", mode="SMART", allow_paid=True))
    assert [(route.provider, route.model) for route in other.routes] == [("openai", "provider-specific")]


def test_smart_keeps_selected_model_first_when_no_failed_probe_exists():
    router = Router(Settings(provider="omniroute", model="selected", mode="SMART",
                             free_models=["other", "selected"]))
    assert [route.model for route in router.routes] == ["selected", "other"]


@pytest.mark.parametrize("mode", ["FREE", "SMART"])
def test_failed_catalogue_never_retries_other_failed_models_or_duplicates(mode):
    settings = Settings(provider="omniroute", model="first", mode=mode,
                        free_models=["first", "second", "second", "bad\nidentifier"])
    health = {model: {"tested": 1, "available": 0} for model in ("first", "second")}
    router = Router(settings, model_health_provider=lambda: health)
    assert router.routes == []
    with pytest.raises(ProviderError, match="No eligible model route"):
        router.complete([{"role": "user", "content": "synthetic"}])
