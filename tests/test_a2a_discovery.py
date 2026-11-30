import json

import pytest

from omnix import a2a_discovery as discovery


IDENT = "a1b2-c3"


class Store:
    def __init__(self, **overrides):
        self.record = {"id": IDENT, "name": "Fixture agent", "kind": "agent", "protocol": "a2a", "endpoint": "https://example.com/.well-known/agent-card.json", "auth": "bearer", "permissions": ["discover"], "revoked": False, **overrides}

    def custom_connections(self):
        return [dict(self.record)]


def test_approved_card_uses_scoped_credential_and_ignores_advertised_url(monkeypatch):
    calls = []
    class Transport:
        def __init__(self, endpoint, hosts, timeout):
            calls.append((endpoint, hosts, timeout))
        def request(self, method, **kwargs):
            calls.append((method, kwargs))
            return 200, json.dumps({"name": "Analyst", "protocolVersion": "0.3.0", "url": "https://untrusted.invalid/", "skills": [{"id": "review"}], "capabilities": {"streaming": True}}).encode()
    monkeypatch.setattr(discovery, "PinnedHTTP", Transport)
    store = Store()
    result = discovery.discover_agent_card(store, IDENT, lambda action: "example.com" in action, lambda record: "fixture-token")
    assert result["skills"] == ["review"] and result["task_delegation"] == "unavailable"
    assert calls[0][1] == ("example.com",)
    assert calls[1][1]["headers"]["Authorization"] == "Bearer fixture-token"
    assert "untrusted.invalid" not in str(result)


def test_denial_and_revocation_before_dispatch_never_read_secret(monkeypatch):
    monkeypatch.setattr(discovery, "PinnedHTTP", lambda *_args, **_kwargs: pytest.fail("network attempted"))
    store = Store()
    with pytest.raises(discovery.AgentDiscoveryError, match="denied"):
        discovery.discover_agent_card(store, IDENT, lambda _: False, lambda _: pytest.fail("secret read"))
    def revoke(_action):
        store.record["revoked"] = True
        return True
    with pytest.raises(discovery.AgentDiscoveryError):
        discovery.discover_agent_card(store, IDENT, revoke, lambda _: pytest.fail("secret read"))


def test_reflected_credential_and_bad_permissions_fail_closed(monkeypatch):
    class Transport:
        def __init__(self, *_args, **_kwargs): pass
        def request(self, *_args, **_kwargs):
            return 200, b'{"name":"fixture-token","skills":[]}'
    monkeypatch.setattr(discovery, "PinnedHTTP", Transport)
    with pytest.raises(discovery.AgentDiscoveryError, match="invalid A2A Agent Card"):
        discovery.discover_agent_card(Store(), IDENT, lambda _: True, lambda _: "fixture-token")
    with pytest.raises(discovery.AgentDiscoveryError):
        discovery.discover_agent_card(Store(permissions=[]), IDENT, lambda _: True, lambda _: pytest.fail("secret read"))
    with pytest.raises(discovery.AgentDiscoveryError, match="HTTPS"):
        discovery.discover_agent_card(Store(endpoint="http://127.0.0.1:8080/card"), IDENT, lambda _: True, lambda _: pytest.fail("secret read"))
