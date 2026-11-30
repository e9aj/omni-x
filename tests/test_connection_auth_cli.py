import pytest

from omnix import a2a_discovery, cli


class Store:
    def __init__(self):
        self.db = self
    def close(self):
        pass
    def custom_connections(self):
        return [{"id": "1234-abcd", "name": "fixture", "kind": "agent", "protocol": "a2a", "endpoint": "https://agent.example/card", "auth": "bearer", "permissions": ["discover"], "revoked": False}]


def test_agent_binding_requires_approval_and_uses_hidden_entry(monkeypatch, capsys):
    stored = []
    monkeypatch.setattr(cli, "Store", Store)
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli, "_approve", lambda message: "agent.example" in message)
    monkeypatch.setattr(cli, "_hidden_secret", lambda _: "synthetic-secret")
    monkeypatch.setattr(a2a_discovery, "bind_credential", lambda store, ident, credential: stored.append((ident, credential)))
    assert cli.main(["connection-auth", "connect", "1234-abcd"]) == 0
    assert stored == [("1234-abcd", "synthetic-secret")]
    assert "synthetic-secret" not in capsys.readouterr().out


def test_agent_binding_denial_never_prompts_or_stores(monkeypatch):
    monkeypatch.setattr(cli, "Store", Store)
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli, "_approve", lambda _: False)
    monkeypatch.setattr(cli, "_hidden_secret", lambda _: pytest.fail("secret requested"))
    monkeypatch.setattr(a2a_discovery, "bind_credential", lambda *_: pytest.fail("secret stored"))
    assert cli.main(["connection-auth", "connect", "1234-abcd"]) == 1
