import pytest

from omnix import cli
from omnix.federation_probe import FederationProbeError


def test_federation_cli_requires_interactive_terminal(monkeypatch):
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: False)
    with pytest.raises(SystemExit):
        cli.main(["federation", "hermes", "8642"])


def test_federation_cli_uses_hidden_credential_and_approval(monkeypatch, capsys):
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli.getpass, "getpass", lambda _: "fixture-secret")
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    calls = []
    def discover(**kwargs):
        calls.append(kwargs)
        assert kwargs["approve"]("fixture action")
        return ["fixture-model"]
    monkeypatch.setattr("omnix.federation_probe.discover_local_agents", discover)
    assert cli.main(["federation", "hermes", "8642"]) == 0
    captured = capsys.readouterr()
    assert "fixture-model" in captured.out
    assert "fixture-secret" not in captured.out + captured.err
    assert calls[0]["port"] == 8642


def test_federation_cli_sanitises_gateway_failure(monkeypatch, capsys):
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli.getpass, "getpass", lambda _: "fixture-secret")
    def fail(**_kwargs):
        raise FederationProbeError("gateway discovery failed")
    monkeypatch.setattr("omnix.federation_probe.discover_local_agents", fail)
    assert cli.main(["federation", "openclaw", "18789"]) == 1
    captured = capsys.readouterr()
    assert "fixture-secret" not in captured.out + captured.err
