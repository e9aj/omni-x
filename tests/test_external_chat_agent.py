import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from omnix.external_chat_agent import delegate_chat
from omnix.external_agent import DelegationError


class Store:
    def __init__(self):
        self.item = {"id": "a-1", "name": "fixture", "kind": "agent", "protocol": "openai-compatible", "endpoint": "https://agent.example/v1", "auth": "bearer", "permissions": ["delegate"], "execution_policy": "external-delegation", "revoked": False}
        self.events = []

    def custom_connections(self):
        return [dict(self.item)]

    def event(self, ident, kind, detail):
        self.events.append((ident, kind, detail))


def test_approved_external_chat_is_bounded_and_not_reported_as_local_action(monkeypatch):
    import omnix.external_chat_agent as module
    monkeypatch.setattr(module, "get_secret", lambda _: "synthetic-secret")
    sent = []
    class Transport:
        def __init__(self, endpoint, hosts, timeout):
            assert endpoint == "https://agent.example/v1/chat/completions"
            assert hosts == ("agent.example",) and timeout == 30
        def request(self, method, body, headers, max_bytes):
            sent.append(json.loads(body))
            assert headers["Authorization"] == "Bearer synthetic-secret" and max_bytes == 1_000_000
            return 200, json.dumps({"choices": [{"message": {"content": "answer"}, "finish_reason": "length"}]}).encode()
    monkeypatch.setattr(module, "PinnedHTTP", Transport)
    store = Store()
    approvals = []
    result = delegate_chat(store, "a-1", "openclaw/default", "synthetic prompt", lambda: SimpleNamespace(mode="SMART", allow_paid=False), lambda text: approvals.append(text) or True)
    assert result["answer"] == "answer" and result["finish_reason"] == "length"
    assert "untrusted" in result["trust"] and "incur costs" in approvals[0]
    assert sent[0]["stream"] is False and "tools" not in sent[0]
    assert all("synthetic prompt" not in detail and "synthetic-secret" not in detail for _, _, detail in store.events)


def test_external_chat_denies_free_mode_and_revocation_before_dispatch(monkeypatch):
    import omnix.external_chat_agent as module
    monkeypatch.setattr(module, "PinnedHTTP", lambda *_args, **_kwargs: pytest.fail("remote request"))
    store = Store()
    with pytest.raises(DelegationError):
        delegate_chat(store, "a-1", "hermes-agent", "fixture", lambda: SimpleNamespace(mode="FREE"), lambda _: True)
    def revoke(_description):
        store.item["revoked"] = True
        return True
    with pytest.raises(DelegationError):
        delegate_chat(store, "a-1", "hermes-agent", "fixture", lambda: SimpleNamespace(mode="SMART"), revoke)


def test_chat_delegation_endpoint_requires_authenticated_ipc(monkeypatch):
    from omnix.desktop_server import Handler
    import omnix.external_chat_agent as module
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "fixture-token")
    calls = []
    monkeypatch.setattr(module, "delegate_chat", lambda store, ident, model, prompt, settings, approve: calls.append((ident, model, prompt)) or {"finish_reason": "stop"})
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = SimpleNamespace(store=object())
    server.approvals = SimpleNamespace(request=lambda _: True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/connections/a-1/chat-delegate"
    body = json.dumps({"model": "hermes-agent", "prompt": "fixture"}).encode()
    try:
        with pytest.raises(urllib.error.HTTPError) as rejected:
            urllib.request.urlopen(urllib.request.Request(url, data=body), timeout=5)
        assert rejected.value.code == 401 and calls == []
        headers = {"Authorization": "Bearer fixture-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
        with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers), timeout=5) as response:
            assert json.load(response)["finish_reason"] == "stop"
        assert calls == [("a-1", "hermes-agent", "fixture")]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
