import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from omnix import a2a_discovery as discovery
from omnix.desktop_server import Handler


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


def test_binding_is_scoped_to_exact_record_and_rejects_other_kinds(monkeypatch):
    recorded = {}
    monkeypatch.setattr(discovery, "set_secret", lambda slot, value: recorded.__setitem__(slot, value))
    store = Store()
    discovery.bind_credential(store, IDENT, "fixture-token")
    assert recorded[discovery._slot(store.record)] == "fixture-token"
    store.record["endpoint"] = "https://other.example/card"
    assert discovery._slot(store.record) not in recorded
    with pytest.raises(discovery.AgentDiscoveryError):
        discovery.bind_credential(Store(kind="model"), IDENT, "fixture-token")


def test_agent_card_endpoint_requires_ipc_auth(monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "test-a2a-token")
    called = []
    def fake(store, ident, approve):
        called.append((ident, approve("fixture")))
        return {"name": "fixture", "task_delegation": "unavailable"}
    monkeypatch.setattr(discovery, "discover_registered_agent", fake)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = SimpleNamespace(store=Store())
    server.approvals = SimpleNamespace(request=lambda _: True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/connections/{IDENT}/agent-card"
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url, data=b"{}"), timeout=5)
        assert denied.value.code == 401 and called == []
        headers = {"Authorization": "Bearer test-a2a-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
        with urllib.request.urlopen(urllib.request.Request(url, data=b"{}", headers=headers), timeout=5) as response:
            assert json.load(response)["task_delegation"] == "unavailable"
        assert called == [(IDENT, True)]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_card_discovery_end_to_end():
    class CardHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            assert self.path == "/.well-known/agent-card.json"
            payload = json.dumps({"name": "Local fixture", "protocolVersion": "0.3.0", "url": "https://not-followed.invalid", "skills": [{"id": "summarise"}], "capabilities": {"streaming": False}}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        def log_message(self, *_args): pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), CardHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    store = Store(endpoint=f"http://127.0.0.1:{server.server_port}/.well-known/agent-card.json", auth="none")
    try:
        summary = discovery.discover_registered_agent(store, IDENT, lambda _: True)
        assert summary["name"] == "Local fixture" and summary["skills"] == ["summarise"]
        assert summary["task_delegation"] == "unavailable"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
