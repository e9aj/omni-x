from dataclasses import replace
from types import SimpleNamespace

import pytest

from omnix.config import Settings
from omnix.desktop_model_probe import review_tool_probe


@pytest.fixture
def settings():
    return Settings(provider="omniroute", mode="FREE", allow_paid=False)


@pytest.mark.parametrize("change", [{"provider": "nvidia"}, {"mode": "SMART"}, {"allow_paid": True}])
def test_probe_rejects_unapproved_policy(settings, change, monkeypatch):
    monkeypatch.setattr("omnix.desktop_model_probe.ModelProbe", lambda *_: pytest.fail("unexpected provider access"))
    with pytest.raises(ValueError):
        review_tool_probe(replace(settings, **change), None, {"model": "example", "confirmed": True})


@pytest.mark.parametrize("body", [{"model": "example"}, {"model": "example", "confirmed": 1},
                                  {"model": " example", "confirmed": True},
                                  {"model": "example", "confirmed": True, "endpoint": "other"}])
def test_probe_requires_exact_confirmation(settings, body, monkeypatch):
    monkeypatch.setattr("omnix.desktop_model_probe.ModelProbe", lambda *_: pytest.fail("unexpected provider access"))
    with pytest.raises(ValueError):
        review_tool_probe(settings, None, body)


@pytest.mark.parametrize("rows,reachable", [([], True), ([{"id": "example", "capabilities": {}}], True),
    ([{"id": "example", "capabilities": {"tool_calling": True}}], False),
    ([{"id": "example", "capabilities": {"tool_calling": True}}] * 2, True)])
def test_no_inference_without_unique_free_tool_catalogue(settings, rows, reachable, monkeypatch):
    class Probe:
        def __init__(self, *_): pass
        def discover(self): return SimpleNamespace(free_models=rows, reachable=reachable)
        def probe(self, *_args, **_kwargs): pytest.fail("unexpected inference")
    monkeypatch.setattr("omnix.desktop_model_probe.ModelProbe", Probe)
    with pytest.raises(ValueError):
        review_tool_probe(settings, None, {"model": "example", "confirmed": True})


def test_probe_returns_only_bounded_evidence(settings, monkeypatch):
    row = {"id": "example", "capabilities": {"tool_calling": True}}
    class Probe:
        def __init__(self, bounded, store):
            assert bounded.provider_request_timeout_seconds <= 20
        def discover(self): return SimpleNamespace(free_models=[row], reachable=True)
        def probe(self, model, tool):
            assert model == row and tool is True
            return {"model": "example", "available": True, "tool_verified": True, "input_tokens": 7,
                    "output_tokens": 3, "latency_ms": 1.23, "raw": "must not be returned"}
    monkeypatch.setattr("omnix.desktop_model_probe.ModelProbe", Probe)
    result = review_tool_probe(settings, None, {"model": "example", "confirmed": True})
    assert result == {"model": "example", "available": True, "tool_verified": True,
                      "input_tokens": 7, "output_tokens": 3, "latency_ms": 1.2, "error": None}
