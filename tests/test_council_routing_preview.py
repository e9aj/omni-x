import pytest

from omnix.config import Settings
from omnix.council import CouncilConfig, CouncilService, ModelRef


def settings():
    return Settings(provider="omniroute", model="m1", mode="FREE", free_models=["m1", "m2", "m3", "m4"])


def test_preview_uses_same_local_selection_without_creating_a_router():
    health = {
        "m1": {"tested": 1, "available": 0},
        "m2": {"tested": 1, "available": 1, "successes": 2, "p95_latency_ms": 40, "private": "hidden"},
        "m3": {"tested": 1, "available": 1, "successes": 2, "p95_latency_ms": 20},
    }
    service = CouncilService(settings(), lambda _: pytest.fail("preview contacted a provider"),
                             model_health_provider=lambda: health)
    preview = service.preview(CouncilConfig(mode="council"))
    assert preview == {"mode": "council", "selection_basis": "discovery_and_local_probe_health",
                       "read_only": True, "routes": [
                           {"provider": "omniroute", "model": "m3", "probe": "available", "probe_evidence": {"successes": 2.0, "failures": None, "p95_latency_ms": 20.0, "updated": None}},
                           {"provider": "omniroute", "model": "m2", "probe": "available", "probe_evidence": {"successes": 2.0, "failures": None, "p95_latency_ms": 40.0, "updated": None}},
                           {"provider": "omniroute", "model": "m4", "probe": "untested", "probe_evidence": None}]}
    refs, basis, _ = service._resolve_routes(CouncilConfig(mode="council"), health)
    assert [(r.provider, r.model) for r in refs] == [(r["provider"], r["model"]) for r in preview["routes"]]
    assert basis == preview["selection_basis"]


def test_preview_rechecks_policy_and_never_exposes_raw_probe_data():
    service = CouncilService(settings(), lambda _: pytest.fail("preview contacted a provider"),
                             model_health_provider=lambda: {"m1": {"tested": 1, "available": 0, "error": "private"}})
    preview = service.preview(CouncilConfig(models=(ModelRef("omniroute", "m1"),)))
    assert preview["routes"][0]["probe"] == "unavailable"
    assert "private" not in str(preview)
    with pytest.raises(PermissionError):
        service.preview(CouncilConfig(models=(ModelRef("omniroute", "not-free"),)))
    with pytest.raises(PermissionError):
        service.preview(CouncilConfig(max_cost_usd=1))
    with pytest.raises(ValueError):
        service.preview(CouncilConfig(mode="research"))


def test_explicit_route_is_revalidated_after_preview():
    current = settings()
    service = CouncilService(current, lambda _: pytest.fail("revoked route contacted a provider"))
    preview = service.preview(CouncilConfig())
    current.free_models = []
    config = CouncilConfig(models=tuple(ModelRef(r["provider"], r["model"]) for r in preview["routes"]))
    with pytest.raises(PermissionError):
        service.run([], config)

def test_preview_handler_reads_only_local_health(monkeypatch):
    from types import SimpleNamespace
    from omnix.desktop_server import Handler
    current = settings()
    monkeypatch.setattr("omnix.desktop_server.load_settings", lambda: current)
    monkeypatch.setattr("omnix.desktop_server.config_path", lambda: SimpleNamespace(exists=lambda: True))
    output = []
    from omnix.model_probe import gateway_probe_scope
    def scoped_health(scope):
        assert scope == gateway_probe_scope(current)
        return {"m1": {"tested": 1, "available": 1}}
    fake_store = SimpleNamespace(gateway_model_health=scoped_health)
    handler = SimpleNamespace(server=SimpleNamespace(tasks=SimpleNamespace(store=fake_store)),
                              _json=lambda status, body: output.append((status, body)))
    Handler._council_preview(handler, {"mode": "standard", "models": []})
    assert output[0][0] == 200
    assert output[0][1]["routes"] == [{"provider": "omniroute", "model": "m1", "probe": "available", "probe_evidence": {"successes": None, "failures": None, "p95_latency_ms": None, "updated": None}}]
    with pytest.raises(ValueError):
        Handler._council_preview(handler, {"mode": "standard", "models": [], "prompt": "not accepted"})


def test_non_omniroute_preview_does_not_read_unrelated_probe_history():
    current = Settings(provider="openrouter", model="example:free", mode="FREE")
    service = CouncilService(current, lambda _: pytest.fail("preview contacted a provider"),
                             model_health_provider=lambda: pytest.fail("unrelated probe history was read"))
    assert service.preview(CouncilConfig())["routes"] == [
        {"provider": "openrouter", "model": "example:free", "probe": "untested", "probe_evidence": None}
    ]
