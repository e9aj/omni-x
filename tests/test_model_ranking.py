import math

from omnix.config import Settings
from omnix.council import CouncilService
from omnix.model_ranking import evidence_rank
from omnix.routing import Router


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
