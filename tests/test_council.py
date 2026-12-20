import pytest

from omnix.config import Settings
from omnix.council import CouncilConfig, CouncilService, ModelRef
from omnix.providers import ProviderError
from omnix.routing import Route, Router


class FakeRouter:
    calls = []

    def __init__(self, settings):
        self.settings = settings

    def complete(self, messages, tools=None, parameters=None):
        self.calls.append((self.settings.provider, self.settings.model, parameters))
        text = f"answer from {self.settings.model} with distinct evidence"
        return ({"choices": [{"message": {"content": text}}],
                 "usage": {"prompt_tokens": 4, "completion_tokens": 3}},
                Route(self.settings.provider, self.settings.model))


def service():
    FakeRouter.calls = []
    return CouncilService(Settings(provider="omniroute", model="m1", mode="FREE", free_models=["m1", "m2", "m3"]), FakeRouter)


def test_standard_is_one_model_and_records_usage():
    result = service().run([{"role": "user", "content": "hello"}])
    assert result.mode == "standard"
    assert len(result.candidates) == 1
    assert result.total_input_tokens == 4
    assert result.answer.startswith("answer from")


def test_council_runs_three_models_and_passes_adaptive_parameters():
    result = service().run([], CouncilConfig(
        mode="council", models=(ModelRef("omniroute", "m1"), ModelRef("omniroute", "m2"), ModelRef("omniroute", "m3")),
        max_concurrency=2, adaptive_parameters={"temperature": 0.1}))
    assert len(result.candidates) == 3
    assert len(FakeRouter.calls) == 3
    assert all(call[2]["temperature"] == 0.1 and call[2]["max_tokens"] == 2048 for call in FakeRouter.calls)
    assert [candidate.model for candidate in result.candidates] == ["m1", "m2", "m3"]
    assert result.answer == "answer from m1 with distinct evidence"


def test_default_council_selects_distinct_discovered_free_models():
    FakeRouter.calls = []
    settings = Settings(provider="omniroute", model="m2", mode="FREE",
                        free_models=["m1", "m2", "m1", "m3", "m4"])
    result = CouncilService(settings, FakeRouter).run([], CouncilConfig(mode="council"))
    assert [candidate.model for candidate in result.candidates] == ["m2", "m1", "m3"]
    assert sorted(model for _, model, _ in FakeRouter.calls) == ["m1", "m2", "m3"]


@pytest.mark.parametrize("mode", ["council", "advanced"])
def test_default_multimodel_mode_fails_before_inference_without_distinct_discovery(mode):
    FakeRouter.calls = []
    with pytest.raises(ValueError, match="distinct discovered free models"):
        CouncilService(Settings(provider="omniroute", model="m1", mode="FREE", free_models=["m1"]), FakeRouter).run([], CouncilConfig(mode=mode))
    assert FakeRouter.calls == []


def test_probe_evidence_ranks_only_automatic_omniroute_choices():
    FakeRouter.calls = []
    settings = Settings(provider="omniroute", model="m1", mode="FREE", free_models=["m1", "m2", "m3", "m4"])
    health = {"m1": {"tested": 1, "available": 0, "free": 1},
              "m2": {"tested": 1, "available": 1, "free": 1, "successes": 3, "p95_latency_ms": 40},
              "m3": {"tested": 1, "available": 1, "free": 1, "successes": 3, "p95_latency_ms": 20}}
    result = CouncilService(settings, FakeRouter, model_health_provider=lambda: health).run([], CouncilConfig(mode="council"))
    assert [c.model for c in result.candidates] == ["m3", "m2", "m4"]
    assert result.selection_basis == "discovery_and_local_probe_health"
    assert "m1" not in [model for _, model, _ in FakeRouter.calls]
    explicit = CouncilService(settings, FakeRouter, model_health_provider=lambda: health).run(
        [], CouncilConfig(mode="council", models=tuple(ModelRef("omniroute", m) for m in ("m1", "m4", "m2"))))
    assert [c.model for c in explicit.candidates] == ["m1", "m4", "m2"]
    assert explicit.selection_basis == "explicit"


@pytest.mark.parametrize("models", [
    (ModelRef("omniroute", "m1"), ModelRef("omniroute", "m1"), ModelRef("omniroute", "m2")),
    (ModelRef("omniroute", "m1"), ModelRef("omniroute", "paid"), ModelRef("omniroute", "m2")),
    (ModelRef("omniroute", "m1"), ModelRef("openai", "gpt"), ModelRef("omniroute", "m2")),
])
def test_invalid_or_unverified_free_routes_fail_before_any_request(models):
    FakeRouter.calls = []
    with pytest.raises((ValueError, PermissionError)):
        service().run([], CouncilConfig(mode="council", models=models))
    assert FakeRouter.calls == []


def test_failed_or_nonfree_probe_cannot_fill_automatic_council():
    FakeRouter.calls = []
    settings = Settings(provider="omniroute", model="m1", mode="FREE", free_models=["m1", "m2", "m3"])
    health = {"m1": {"tested": 1, "available": 0}, "m2": {"tested": 1, "available": 1, "free": 0}}
    with pytest.raises(ValueError, match="distinct discovered free models"):
        CouncilService(settings, FakeRouter, model_health_provider=lambda: health).run([], CouncilConfig(mode="council"))
    assert FakeRouter.calls == []


def test_short_explicit_council_list_is_not_silently_repeated():
    with pytest.raises(ValueError, match="3 explicit model choices"):
        service().run([], CouncilConfig(mode="council", models=(ModelRef("omniroute", "m1"),)))
    assert FakeRouter.calls == []


def test_council_pins_primary_route_and_never_calls_fallback(monkeypatch):
    attempted = []

    class FailingClient:
        def __init__(self, settings):
            attempted.append((settings.provider, settings.model))

        def complete(self, *_args, **_kwargs):
            raise ProviderError("synthetic primary failure")

    monkeypatch.setattr("omnix.routing.execute_provider",
                        lambda settings, messages, tools, parameters, *_args, **_kwargs:
                        FailingClient(settings).complete(messages, tools, parameters))
    settings = Settings(provider="omniroute", model="m1", mode="FREE", free_models=["m1", "m2", "m3"])
    result = CouncilService(settings).run([], CouncilConfig(mode="standard"))
    assert attempted == [("omniroute", "m1")]
    assert result.candidates[0].error is not None
    assert "policy changed" in result.candidates[0].error


def test_council_preserves_existing_route_guard_and_rejects_changed_model(monkeypatch):
    attempted = []
    guards = []

    class SuccessfulClient:
        def __init__(self, settings):
            attempted.append((settings.provider, settings.model))

        def complete(self, *_args, **_kwargs):
            return {"model": "different-model", "choices": [{"message": {"content": "wrong route"}}]}

    def factory(settings):
        router = Router(settings)
        router.route_guard = lambda route: guards.append(route) or True
        return router

    monkeypatch.setattr("omnix.routing.execute_provider",
                        lambda settings, messages, tools, parameters, *_args, **_kwargs:
                        SuccessfulClient(settings).complete(messages, tools, parameters))
    settings = Settings(provider="omniroute", model="m1", mode="FREE", free_models=["m1"])
    result = CouncilService(settings, factory).run([], CouncilConfig(mode="standard"))
    assert attempted == [("omniroute", "m1")]
    assert guards == [Route("omniroute", "m1")]
    assert result.candidates[0].content == ""
    assert "different model route" in (result.candidates[0].error or "")


def test_council_existing_guard_can_deny_requested_route_before_inference(monkeypatch):
    monkeypatch.setattr("omnix.routing.execute_provider", lambda *_args, **_kwargs: pytest.fail("denied route reached inference"))

    def factory(settings):
        router = Router(settings)
        router.route_guard = lambda _route: False
        return router

    settings = Settings(provider="omniroute", model="m1", mode="FREE", free_models=["m1", "m2"])
    result = CouncilService(settings, factory).run([], CouncilConfig(mode="standard"))
    assert "policy changed" in (result.candidates[0].error or "")


def test_research_requires_explicit_model_group():
    with pytest.raises(ValueError):
        service().run([], CouncilConfig(mode="research"))


def test_paid_council_is_denied_without_explicit_policy():
    with pytest.raises(PermissionError):
        service().run([], CouncilConfig(mode="standard", free_only=False, max_cost_usd=1))


def test_robustness_testing_requires_explicit_authorisation():
    with pytest.raises(PermissionError):
        service().authorised_robustness_test(["safe capability probe"])


def test_benchmark_returns_measured_candidates():
    candidates = service().benchmark_models(["return a short capability answer"], CouncilConfig(
        mode="research", models=(ModelRef("omniroute", "m1"),)))
    assert candidates[0].input_tokens == 4
    assert candidates[0].latency_ms >= 0
