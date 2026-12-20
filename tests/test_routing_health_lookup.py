"""Tool admission checks each attempted model against fresh, scoped evidence."""
from omnix.config import Settings
from omnix.routing import Route, Router
from omnix.model_probe_scope import gateway_probe_scope


def test_fallback_tool_checks_use_fresh_per_model_evidence(monkeypatch):
    catalogue = {"first": {"tested": 1, "available": 1, "tool_verified": 0},
                 "second": {"tested": 1, "available": 1, "tool_verified": 1, "tool_probe_verified": 1}}
    full_reads, lookups, executed = [], [], []

    def full():
        full_reads.append(True)
        return catalogue

    def lookup(model):
        lookups.append(model)
        return {model: dict(catalogue[model])} if model in catalogue else {}

    class Client:
        def __init__(self, settings):
            executed.append(settings.model)

        def complete(self, *_args):
            return {"choices": [{"message": {"content": "fixture"}}], "usage": {}}

    monkeypatch.setattr("omnix.routing.ModelClient", Client)
    settings = Settings(provider="omniroute", model="first", mode="SMART", allow_paid=True,
                        free_models=["first", "second"])
    catalogue["second"]["tool_probe_scope"] = gateway_probe_scope(settings)
    catalogue["first"]["tool_probe_scope"] = gateway_probe_scope(settings)
    router = Router(settings, model_health_provider=full, model_health_lookup=lookup)
    router.routes = [Route("omniroute", "first"), Route("omniroute", "second")]
    _, selected = router.complete([], requires_tools=True)
    assert selected.model == "second"
    assert not full_reads and lookups == ["first", "second", "first", "second"] and executed == ["second"]
    catalogue["first"]["tool_verified"] = 1
    catalogue["first"]["tool_probe_verified"] = 1
    _, selected = router.complete([], requires_tools=True)
    assert selected.model == "first" and lookups[-1] == "first"
    assert not full_reads


def test_large_route_sets_use_one_catalogue_for_initial_ranking():
    calls = []
    models = [f"model-{i}" for i in range(5)]
    settings = Settings(provider="omniroute", model=models[0], mode="FREE", free_models=models)
    router = Router(settings, model_health_provider=lambda: calls.append("catalogue") or {},
                    model_health_lookup=lambda model: calls.append(model) or {})
    assert len(router.routes) == 5
    assert calls == ["catalogue"]


def test_tool_ranking_uses_scoped_evidence_and_rechecks_selected_route(monkeypatch):
    evidence = {"first": {"tested": 0}, "second": {"tested": 1, "available": 1, "tool_verified": 1, "tool_probe_verified": 1}}
    calls = []

    def lookup(model):
        calls.append(model)
        return {model: dict(evidence[model])}

    class Client:
        def __init__(self, settings):
            assert settings.model == "second"

        def complete(self, *_args):
            return {"choices": [{"message": {"content": "fixture"}}], "usage": {}}

    monkeypatch.setattr("omnix.routing.ModelClient", Client)
    settings = Settings(provider="omniroute", model="first", mode="FREE", free_models=["first", "second"])
    evidence["second"]["tool_probe_scope"] = gateway_probe_scope(settings)
    router = Router(settings, model_health_provider=lambda: (_ for _ in ()).throw(AssertionError("full read")),
                    model_health_lookup=lookup)
    _, route = router.complete([], requires_tools=True)
    assert route.model == "second"
    assert calls == ["first", "second", "first", "second", "second"]
