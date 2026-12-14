from dataclasses import replace

import pytest

from omnix.config import Settings
from omnix.hermes_primary import HermesPrimaryError, run_hermes_primary_probe, run_hermes_tool_probe


def test_hermes_primary_refuses_paid_or_ambiguous_routes():
    with pytest.raises(HermesPrimaryError, match="FREE mode"):
        run_hermes_primary_probe(Settings(mode="SMART", provider="omniroute", model="auto/best-free"), "hello")
    with pytest.raises(HermesPrimaryError, match="explicitly free"):
        run_hermes_primary_probe(replace(Settings(mode="FREE", provider="omniroute"), model="unknown-model"), "hello")


def test_hermes_primary_requires_managed_install(monkeypatch):
    settings = Settings(mode="FREE", provider="omniroute", model="auto/best-free", base_url="http://127.0.0.1:20128/v1")
    monkeypatch.setattr("omnix.hermes_primary.installed_hermes_source", lambda: None)
    monkeypatch.setattr("omnix.hermes_primary.hermes_python", lambda: None)
    with pytest.raises(HermesPrimaryError, match="managed Hermes"):
        run_hermes_primary_probe(settings, "hello")


def test_hermes_tool_probe_sends_payload_only_over_pipe_and_filters_environment(tmp_path, monkeypatch):
    import json
    import subprocess

    settings = Settings(mode="FREE", provider="omniroute", model="auto/best-free", base_url="http://127.0.0.1:20128/v1")
    observed = {}

    class FakeProcess:
        returncode = 0

        def communicate(self, input=None, timeout=None):
            observed["payload"] = json.loads(input)
            observed["timeout"] = timeout
            return '{"answer":"synthetic result"}\n', ""

    def fake_popen(arguments, **options):
        observed["arguments"] = arguments
        observed["options"] = options
        return FakeProcess()

    monkeypatch.setattr("omnix.hermes_primary.installed_hermes_source", lambda: tmp_path)
    monkeypatch.setattr("omnix.hermes_primary.hermes_python", lambda: tmp_path / "hermes-python.exe")
    monkeypatch.setattr("omnix.hermes_primary.get_secret", lambda _name: None)
    monkeypatch.setattr("omnix.hermes_primary._skill_payload", lambda _prompt: {})
    monkeypatch.setattr("omnix.hermes_primary._record_omnix_session", lambda *_args: None)
    monkeypatch.setattr("omnix.hermes_primary.subprocess.Popen", fake_popen)
    monkeypatch.setenv("UNRELATED_PRIVATE_ENV", "do-not-inherit")

    result = run_hermes_tool_probe(settings, "fixture request", str(tmp_path), timeout=3)
    assert result["answer"] == "synthetic result"
    assert len(observed["arguments"]) == 3
    assert observed["options"]["stdin"] == subprocess.PIPE
    assert observed["payload"]["prompt"] == "fixture request"
    assert observed["timeout"] == 3
    assert "UNRELATED_PRIVATE_ENV" not in observed["options"]["env"]
    assert observed["options"]["env"]["OMNIX_HERMES_PRIMARY"] == "1"
