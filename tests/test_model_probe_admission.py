import pytest

from omnix.config import Settings
from omnix.discovery import Discovery
from omnix.model_probe import ModelProbe
from omnix.providers import ProviderError


class Records:
    def __init__(self):
        self.rows = []

    def record_model_probe(self, row):
        self.rows.append(row.copy())


def test_probe_requires_latest_discovered_free_models_before_dispatch(monkeypatch):
    records = Records()
    probe = ModelProbe(Settings(base_url="http://127.0.0.1:20128/v1"), records)
    free = {"id": "free", "capabilities": {"tool_calling": False}}
    discovery = Discovery("fixture", True, False, [free], [free])
    monkeypatch.setattr("omnix.model_probe.discover_omniroute", lambda _settings: discovery)
    monkeypatch.setattr("omnix.model_probe.ModelClient", lambda *_: pytest.fail("provider accessed"))
    with pytest.raises(ProviderError):
        probe.probe(free)
    probe.discover()
    with pytest.raises(ProviderError):
        probe.probe_models([free, {"id": "paid"}])
    with pytest.raises(ProviderError):
        probe.probe(free, tool=True)
    discovery.reachable = False
    probe.discover()
    with pytest.raises(ProviderError):
        probe.probe(free)
    assert records.rows == []


@pytest.mark.parametrize(("message", "tool", "expected"), [
    ({"content": "OMNIX_PROBE_OK"}, False, True),
    ({"content": "wrong"}, False, False),
    ({"tool_calls": [{"function": {"name": "list_directory", "arguments": '{"path":"."}'}}]}, True, True),
    ({"tool_calls": [{"function": {"name": "list_directory", "arguments": '{"path":"other"}'}}]}, True, False),
    ({"tool_calls": [{"function": None}]}, True, False),
])
def test_probe_records_only_matching_synthetic_responses(monkeypatch, message, tool, expected):
    model = {"id": "free", "capabilities": {"tool_calling": True}}
    monkeypatch.setattr("omnix.model_probe.discover_omniroute", lambda _: Discovery("fixture", True, False, [model], [model]))

    class Client:
        def __init__(self, settings):
            assert settings.mode == "FREE" and not settings.allow_paid

        def complete(self, *_args):
            return {"choices": [{"message": message}], "usage": {"prompt_tokens": 2, "completion_tokens": 3}}

    monkeypatch.setattr("omnix.model_probe.ModelClient", Client)
    records = Records()
    probe = ModelProbe(Settings(), records)
    probe.discover()
    result = probe.probe(model, tool)
    assert result["available"] is expected
    assert result["tool_verified"] is (expected and tool)
    assert result["usage_reported"] is True
    assert records.rows[0]["input_tokens"] == 2


def test_probe_uses_catalogue_metadata_and_deduplicates_batch(monkeypatch):
    model = {"id": "free", "capabilities": {"tool_calling": False}, "context_length": 123}
    monkeypatch.setattr("omnix.model_probe.discover_omniroute", lambda _: Discovery("fixture", True, False, [model], [model]))
    records = Records()

    class Client:
        def __init__(self, settings):
            assert settings.free_models == ["free"]

        def complete(self, _messages, schemas, parameters):
            assert schemas is None and parameters["max_tokens"] == 64
            return {"choices": [{"message": {"content": "OMNIX_PROBE_OK"}}]}

    monkeypatch.setattr("omnix.model_probe.ModelClient", Client)
    probe = ModelProbe(Settings(), records)
    probe.discover()
    forged = {"id": "free", "capabilities": {"tool_calling": True}, "context_length": 999}
    assert len(probe.probe_models([forged, forged])) == 1
    assert records.rows[0]["context_length"] == 123
    assert records.rows[0]["declared_tool_calling"] is False
    assert records.rows[0]["usage_reported"] is False
