from dataclasses import replace
from types import SimpleNamespace

import pytest

from omnix.config import Settings
from omnix.desktop_model_probe import review_tool_probe
from omnix.model_probe_scope import gateway_probe_scope


@pytest.fixture
def settings():
    return Settings(provider="omniroute", mode="FREE", allow_paid=False)


def confirmed(settings):
    return {"model": "example", "confirmed": True, "scope": gateway_probe_scope(settings)}


@pytest.mark.parametrize("change", [{"provider": "nvidia"}, {"mode": "SMART"}, {"allow_paid": True}])
def test_probe_rejects_unapproved_policy(settings, change, monkeypatch):
    monkeypatch.setattr("omnix.desktop_model_probe.ModelProbe", lambda *_: pytest.fail("unexpected provider access"))
    with pytest.raises(ValueError):
        review_tool_probe(replace(settings, **change), None, confirmed(settings))


@pytest.mark.parametrize("body", [{"model": "example"}, {"model": "example", "confirmed": 1},
                                  {"model": " example", "confirmed": True},
                                  {"model": "example", "confirmed": True, "endpoint": "other"}])
def test_probe_requires_exact_confirmation(settings, body, monkeypatch):
    monkeypatch.setattr("omnix.desktop_model_probe.ModelProbe", lambda *_: pytest.fail("unexpected provider access"))
    with pytest.raises(ValueError):
        review_tool_probe(settings, None, {"scope": gateway_probe_scope(settings), **body})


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
        review_tool_probe(settings, None, confirmed(settings))


def test_probe_returns_only_bounded_evidence(settings, monkeypatch):
    row = {"id": "example", "capabilities": {"tool_calling": True}}
    class Probe:
        def __init__(self, bounded, store):
            assert bounded.provider_request_timeout_seconds <= 20
            assert bounded.retry_limit == 0
        def discover(self): return SimpleNamespace(free_models=[row], reachable=True)
        def probe(self, model, tool):
            assert model == row and tool is True
            return {"model": "example", "available": True, "tool_verified": True, "usage_reported": True, "input_tokens": 7,
                    "output_tokens": 3, "latency_ms": 1.23, "raw": "must not be returned"}
    monkeypatch.setattr("omnix.desktop_model_probe.ModelProbe", Probe)
    result = review_tool_probe(settings, None, confirmed(settings))
    assert result == {"model": "example", "available": True, "tool_verified": True,
                      "input_tokens": 7, "output_tokens": 3, "latency_ms": 1.2, "error": None}


def test_missing_usage_is_not_reported_as_zero(settings, monkeypatch):
    row = {"id": "example", "capabilities": {"tool_calling": True}}
    class Probe:
        def __init__(self, *_): pass
        def discover(self): return SimpleNamespace(free_models=[row], reachable=True)
        def probe(self, *_args, **_kwargs):
            return {"model": "example", "available": True, "tool_verified": True,
                    "input_tokens": 0, "output_tokens": 0, "usage_reported": False, "latency_ms": 2}
    monkeypatch.setattr("omnix.desktop_model_probe.ModelProbe", Probe)
    result = review_tool_probe(settings, None, confirmed(settings))
    assert result["input_tokens"] is None and result["output_tokens"] is None


def test_concurrent_probe_is_rejected_before_provider_access(settings, monkeypatch):
    from omnix.desktop_model_probe import _probe_lock
    monkeypatch.setattr("omnix.desktop_model_probe.ModelProbe", lambda *_: pytest.fail("unexpected provider access"))
    with _probe_lock:
        with pytest.raises(ValueError, match="already running"):
            review_tool_probe(settings, None, confirmed(settings))


def test_changed_gateway_rejects_confirmation_before_provider_access(settings, monkeypatch):
    monkeypatch.setattr("omnix.desktop_model_probe.ModelProbe", lambda *_: pytest.fail("unexpected provider access"))
    body = confirmed(settings)
    with pytest.raises(ValueError, match="gateway changed"):
        review_tool_probe(replace(settings, base_url="http://127.0.0.1:20129/v1"), None, body)
