"""Tool admission checks each attempted model against fresh, scoped evidence."""
from omnix.config import Settings
from omnix.routing import Route, Router


def test_fallback_tool_checks_use_fresh_per_model_evidence(monkeypatch):
    catalogue = {"first": {"tested": 1, "available": 1, "tool_verified": 0},
                 "second": {"tested": 1, "available": 1, "tool_verified": 1}}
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
    router = Router(settings, model_health_provider=full, model_health_lookup=lookup)
    router.routes = [Route("omniroute", "first"), Route("omniroute", "second")]
    _, selected = router.complete([], requires_tools=True)
    assert selected.model == "second"
    assert len(full_reads) == 1 and lookups == ["first", "second"] and executed == ["second"]
    catalogue["first"]["tool_verified"] = 1
    _, selected = router.complete([], requires_tools=True)
    assert selected.model == "first" and lookups[-1] == "first"
    assert len(full_reads) == 1
