import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from omnix.external_agent import DelegationError, delegate
from omnix.desktop_server import Handler


class Store:
    def __init__(self):
        self.record = {"id": "a-1", "name": "fixture", "kind": "agent", "protocol": "a2a", "endpoint": "https://agent.example/card", "auth": "bearer", "permissions": ["discover", "delegate"], "execution_policy": "external-delegation", "revoked": False}
        self.events = []

    def custom_connections(self):
        return [dict(self.record)]

    def event(self, ident, kind, detail):
        self.events.append((ident, kind, detail))


def setup_fixture(monkeypatch):
    import omnix.external_agent as module
    monkeypatch.setattr(module, "get_secret", lambda _: "synthetic-secret")
    monkeypatch.setattr(module, "discover_agent_card", lambda *_: {"protocol_version": "0.3.0"})
    sent = []
    class Transport:
        def __init__(self, endpoint, allowed_hosts, timeout):
            assert endpoint == "https://agent.example/rpc"
            assert allowed_hosts == ("agent.example",)
        def request(self, method, body, headers, max_bytes):
            request = json.loads(body)
            sent.append((request, headers, max_bytes))
            return 200, json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": {"kind": "message", "role": "agent", "parts": [{"kind": "text", "text": "fixture result"}]}}).encode()
    monkeypatch.setattr(module, "PinnedHTTP", Transport)
    return sent


def test_delegation_requires_nonfree_policy_and_explicit_approval(monkeypatch):
    sent = setup_fixture(monkeypatch)
    store = Store()
    with pytest.raises(DelegationError, match="paid usage"):
        delegate(store, "a-1", "https://agent.example/rpc", "fixture", lambda: SimpleNamespace(mode="FREE", allow_paid=True), lambda _: True)
    with pytest.raises(DelegationError, match="paid usage"):
        delegate(store, "a-1", "https://agent.example/rpc", "fixture", lambda: SimpleNamespace(mode="invalid", allow_paid=True), lambda _: True)
    with pytest.raises(DelegationError, match="denied"):
        delegate(store, "a-1", "https://agent.example/rpc", "fixture", lambda: SimpleNamespace(mode="SMART", allow_paid=True), lambda _: False)
    assert sent == [] and store.events == []


def test_delegation_sends_one_bounded_request_and_audits_without_prompt(monkeypatch):
    sent = setup_fixture(monkeypatch)
    store = Store()
    approvals = []
    result = delegate(store, "a-1", "https://agent.example/rpc", "private synthetic prompt", lambda: SimpleNamespace(mode="SMART", allow_paid=True), lambda text: approvals.append(text) or True)
    assert result["result"]["parts"][0]["text"] == "fixture result"
    assert len(sent) == 1 and sent[0][0]["method"] == "message/send" and sent[0][2] == 100000
    assert "incur costs" in approvals[0] and "cancellation" in approvals[0]
    assert [entry[1] for entry in store.events] == ["external_delegation_started", "external_delegation_response"]
    assert all("private synthetic prompt" not in entry[2] and "synthetic-secret" not in entry[2] for entry in store.events)


def test_delegation_rejects_endpoint_change_and_revocation(monkeypatch):
    sent = setup_fixture(monkeypatch)
    store = Store()
    with pytest.raises(DelegationError, match="registered agent origin"):
        delegate(store, "a-1", "https://elsewhere.example/rpc", "fixture", lambda: SimpleNamespace(mode="SMART", allow_paid=True), lambda _: True)
    def revoke(_):
        store.record["revoked"] = True
        return True
    with pytest.raises((DelegationError, RuntimeError), match="unavailable|changed"):
        delegate(store, "a-1", "https://agent.example/rpc", "fixture", lambda: SimpleNamespace(mode="SMART", allow_paid=True), revoke)
    assert sent == []


def test_paid_authorisation_revoked_during_approval_blocks_dispatch(monkeypatch):
    sent = setup_fixture(monkeypatch)
    store = Store()
    settings = SimpleNamespace(mode="SMART", allow_paid=True)
    def revoke(_):
        settings.allow_paid = False
        return True
    with pytest.raises(DelegationError, match="paid usage"):
        delegate(store, "a-1", "https://agent.example/rpc", "fixture", lambda: settings, revoke)
    assert sent == [] and store.events == []


def test_post_dispatch_audit_failure_preserves_received_result(monkeypatch):
    sent = setup_fixture(monkeypatch)
    store = Store()
    original_event = store.event
    def event(ident, kind, detail):
        if kind == "external_delegation_response":
            raise OSError("synthetic disk failure")
        original_event(ident, kind, detail)
    store.event = event
    result = delegate(store, "a-1", "https://agent.example/rpc", "fixture", lambda: SimpleNamespace(mode="SMART", allow_paid=True), lambda _: True)
    assert result["result"]["parts"][0]["text"] == "fixture result"
    assert "could not be recorded" in result["audit_warning"] and len(sent) == 1


def test_delegate_endpoint_rejects_unauthenticated_and_dispatches_with_approval(monkeypatch):
    sent = setup_fixture(monkeypatch)
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-ipc-token")
    monkeypatch.setattr("omnix.desktop_server.load_settings", lambda: SimpleNamespace(mode="SMART", allow_paid=True))
    store = Store()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = SimpleNamespace(store=store)
    server.approvals = SimpleNamespace(request=lambda _: True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/connections/a-1/delegate"
    body = json.dumps({"task_url": "https://agent.example/rpc", "prompt": "synthetic request"}).encode()
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url, data=body), timeout=5)
        assert denied.value.code == 401 and not sent
        headers = {"Authorization": "Bearer synthetic-ipc-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
        with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers), timeout=5) as response:
            assert json.load(response)["result"]["parts"][0]["text"] == "fixture result"
        assert len(sent) == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
