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

    def has_exact_event(self, kind, detail):
        return any(event_kind == kind and event_detail == detail for _, event_kind, event_detail in self.events)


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
    with pytest.raises(DelegationError, match="Strict Free"):
        delegate(store, "a-1", "https://agent.example/rpc", "fixture", lambda: SimpleNamespace(mode="FREE", allow_paid=True), lambda _: True)
    with pytest.raises(DelegationError, match="unknown mode"):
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


def test_switch_to_free_during_approval_blocks_dispatch(monkeypatch):
    sent = setup_fixture(monkeypatch)
    store = Store()
    settings = SimpleNamespace(mode="SMART", allow_paid=True)
    def revoke(_):
        settings.mode = "FREE"
        return True
    with pytest.raises(DelegationError, match="Strict Free"):
        delegate(store, "a-1", "https://agent.example/rpc", "fixture", lambda: settings, revoke)
    assert sent == [] and store.events == []


def test_external_delegation_does_not_require_paid_flag(monkeypatch):
    sent = setup_fixture(monkeypatch)
    result = delegate(Store(), "a-1", "https://agent.example/rpc", "fixture", lambda: SimpleNamespace(mode="SMART", allow_paid=False), lambda _: True)
    assert result["result"]["kind"] == "message" and len(sent) == 1


def test_bounded_task_poll_and_cancel_with_explicit_approval(monkeypatch):
    import omnix.external_agent as module
    from omnix.external_agent import task_operation, _owned_task_detail
    monkeypatch.setattr(module, "get_secret", lambda _: "synthetic-secret")
    monkeypatch.setattr(module.time, "sleep", lambda _: None)
    calls = []
    class Transport:
        def __init__(self, endpoint, hosts, timeout):
            assert endpoint == "https://agent.example/rpc"
        def request(self, method, body, headers, max_bytes):
            request = json.loads(body)
            calls.append(request["method"])
            state = "working" if len(calls) == 1 else "completed"
            return 200, json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": {"kind": "task", "id": "task-1", "status": {"state": state}}}).encode()
    monkeypatch.setattr(module, "PinnedHTTP", Transport)
    store = Store()
    with pytest.raises(DelegationError, match="not recorded"):
        task_operation(store, "a-1", "https://agent.example/rpc", "task-1", "get", 1, lambda: SimpleNamespace(mode="SMART"), lambda _: True)
    store.event("fixture", "external_task_owned", _owned_task_detail("a-1", "https://agent.example/rpc", "task-1"))
    result = task_operation(store, "a-1", "https://agent.example/rpc", "task-1", "get", 5, lambda: SimpleNamespace(mode="SMART", allow_paid=False), lambda _: True)
    assert result["result"]["status"]["state"] == "completed" and result["requests"] == 2
    result = task_operation(store, "a-1", "https://agent.example/rpc", "task-1", "cancel", 1, lambda: SimpleNamespace(mode="FREE", allow_paid=False), lambda _: True)
    assert calls[-1] == "tasks/cancel" and "not enforced" in result["limitations"]
    with pytest.raises(DelegationError, match="Strict Free"):
        task_operation(store, "a-1", "https://agent.example/rpc", "task-1", "get", 1, lambda: SimpleNamespace(mode="FREE"), lambda _: True)


def test_received_remote_task_is_recorded_for_same_endpoint_only(monkeypatch):
    import omnix.external_agent as module
    from omnix.external_agent import task_operation
    monkeypatch.setattr(module, "get_secret", lambda _: "synthetic-secret")
    monkeypatch.setattr(module, "discover_agent_card", lambda *_: {"protocol_version": "0.3.0"})
    class Transport:
        def __init__(self, endpoint, hosts, timeout):
            self.endpoint = endpoint
        def request(self, method, body, headers, max_bytes):
            request = json.loads(body)
            return 200, json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": {"kind": "task", "id": "task-1", "status": {"state": "working"}}}).encode()
    monkeypatch.setattr(module, "PinnedHTTP", Transport)
    store = Store()
    settings = lambda: SimpleNamespace(mode="SMART", allow_paid=False)
    delegate(store, "a-1", "https://agent.example/rpc", "fixture", settings, lambda _: True)
    assert any(kind == "external_task_owned" for _, kind, _ in store.events)
    with pytest.raises(DelegationError, match="not recorded"):
        task_operation(store, "a-1", "https://agent.example/other", "task-1", "get", 1, settings, lambda _: True)
    result = task_operation(store, "a-1", "https://agent.example/rpc", "task-1", "get", 1, settings, lambda _: True)
    assert result["result"]["id"] == "task-1"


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


def test_task_operation_endpoint_authenticates_and_returns_status(monkeypatch):
    import omnix.external_agent as module
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-ipc-token")
    monkeypatch.setattr("omnix.desktop_server.load_settings", lambda: SimpleNamespace(mode="SMART", allow_paid=False))
    monkeypatch.setattr(module, "get_secret", lambda _: "synthetic-secret")
    class Transport:
        def __init__(self, *_args, **_kwargs): pass
        def request(self, method, body, headers, max_bytes):
            request = json.loads(body)
            return 200, json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": {"kind": "task", "id": "task-1", "status": {"state": "completed"}}}).encode()
    monkeypatch.setattr(module, "PinnedHTTP", Transport)
    store = Store()
    store.event("fixture", "external_task_owned", module._owned_task_detail("a-1", "https://agent.example/rpc", "task-1"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = SimpleNamespace(store=store)
    server.approvals = SimpleNamespace(request=lambda _: True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/connections/a-1/task"
    data = json.dumps({"task_url": "https://agent.example/rpc", "task_id": "task-1", "action": "get", "max_polls": 1}).encode()
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=5)
        assert denied.value.code == 401
        headers = {"Authorization": "Bearer synthetic-ipc-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=5) as response:
            assert json.load(response)["result"]["status"]["state"] == "completed"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
