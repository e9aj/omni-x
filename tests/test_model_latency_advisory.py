import pytest

from omnix.config import Settings
from omnix.model_probe_scope import gateway_probe_scope
from omnix.model_route_preview import preview_model_routes


def test_latency_advisory_is_scoped_read_only_and_strict_free():
    settings = Settings(provider="omniroute", model="first", mode="FREE", free_models=["first", "second", "third"])
    scope = gateway_probe_scope(settings)
    def probe(model, latency, successes=3, errors=0):
        return {"model": model, "gateway_scope": scope, "tested": 1, "available": 1,
                "successes": successes, "timeouts": errors, "auth_failures": 0,
                "rate_limits": 0, "provider_errors": 0, "p95_latency_ms": latency}
    health = {"first": probe("first", 100), "second": probe("second", 10, errors=1),
              "third": probe("third", 50)}
    actual = {"omniroute": {"healthy": 1, "latency_ms": 321, "updated": 1000, "last_error": "private"}}
    preview = preview_model_routes(settings, health, actual)
    assert preview["routes"][0]["model"] == "first"
    assert preview["latency_recommendation"]["model"] == "third"
    assert preview["provider_last_success"]["last_success_ms"] == 321
    assert "private" not in str(preview)
    health["third"]["gateway_scope"] = "wrong"
    health["first"]["successes"] = 1
    health["second"]["p95_latency_ms"] = float("nan")
    assert preview_model_routes(settings, health, actual)["latency_recommendation"] is None


@pytest.mark.parametrize("latency", [float("inf"), -1, True, None])
def test_invalid_actual_latency_is_withheld(latency):
    settings = Settings(provider="openai", model="example", mode="FREE")
    preview = preview_model_routes(settings, {}, {"openai": {"healthy": 1, "latency_ms": latency, "updated": 1}})
    assert preview["provider_last_success"] is None
    assert preview["latency_recommendation"] is None
