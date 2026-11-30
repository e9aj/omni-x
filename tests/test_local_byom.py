import json
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from omnix import local_byom
from omnix.local_byom import LocalModelError, health, infer
from omnix.desktop_server import Handler
from omnix.store import Store


class Fixture(BaseHTTPRequestHandler):
    calls = []

    def log_message(self, *_args):
        pass

    def do_GET(self):
        self.calls.append(("GET", self.path))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"data":[{"id":"fixture-model"}]}')

    def do_POST(self):
        self.calls.append(("POST", self.path))
        self.body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.body["max_tokens"] == 256 and "tools" not in self.body
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"choices":[{"message":{"content":"fixture answer"}}],"usage":{"total_tokens":7}}')


@pytest.fixture
def local_model(tmp_path):
    Fixture.calls = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    store = Store(tmp_path / "state.sqlite")
    ident = store.save_connection("fixture", {"kind": "model", "protocol": "openai-compatible", "endpoint": f"http://127.0.0.1:{server.server_port}/v1", "auth": "none", "billing": "free", "permissions": ["discover", "inference"]})
    try:
        yield store, ident
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.db.close()


def test_local_model_discovery_and_inference_require_approval(local_model):
    store, ident = local_model
    with pytest.raises(LocalModelError, match="denied"):
        health(store, ident, lambda _: False)
    assert Fixture.calls == []
    approvals = []
    assert health(store, ident, lambda action: approvals.append(action) or True)["models"] == ["fixture-model"]
    result = infer(store, ident, "fixture-model", "synthetic prompt", lambda action: approvals.append(action) or True)
    assert result["answer"] == "fixture answer"
    assert Fixture.calls == [("GET", "/v1/models"), ("GET", "/v1/models"), ("POST", "/v1/chat/completions")]
    assert "synthetic prompt" not in approvals[-1] and "SHA-256" in approvals[-1]


def test_revoke_during_approval_and_unadvertised_model_fail_closed(local_model):
    store, ident = local_model
    with pytest.raises(LocalModelError, match="not advertised"):
        infer(store, ident, "unknown", "fixture", lambda _: True)
    assert all(method != "POST" for method, _ in Fixture.calls)
    Fixture.calls.clear()
    def revoke(_action):
        store.revoke_connection(ident)
        return True
    with pytest.raises(LocalModelError, match="revoked"):
        infer(store, ident, "fixture-model", "fixture", revoke)
    assert Fixture.calls == []


@pytest.mark.parametrize("overrides", [
    {"endpoint": "https://example.com/v1"},
    {"endpoint": "http://127.0.0.1:1234/other"},
    {"auth": "bearer"},
    {"billing": "api"},
    {"permissions": ["discover"]},
    {"kind": "agent"},
])
def test_unsupported_connections_never_send_prompt(tmp_path, overrides):
    store = Store(tmp_path / "state.sqlite")
    metadata = {"kind": "model", "protocol": "openai-compatible", "endpoint": "http://127.0.0.1:1234/v1", "auth": "none", "billing": "free", "permissions": ["discover", "inference"]}
    metadata.update(overrides)
    ident = store.save_connection("fixture", metadata)
    try:
        with pytest.raises(LocalModelError):
            infer(store, ident, "fixture-model", "fixture", lambda _: pytest.fail("unexpected approval"))
    finally:
        store.db.close()


def test_authenticated_desktop_endpoint_executes_approved_local_model(local_model, monkeypatch):
    store, ident = local_model
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-test-token")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = SimpleNamespace(store=store)
    server.approvals = SimpleNamespace(request=lambda _action: True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/connections/{ident}/execute"
    data = json.dumps({"model": "fixture-model", "prompt": "fixture"}).encode()
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=5)
        assert denied.value.code == 401 and Fixture.calls == []
        headers = {"Authorization": "Bearer synthetic-test-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=10) as response:
            assert json.load(response)["answer"] == "fixture answer"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_model_deadline_interrupts_slow_drip(monkeypatch):
    class Drip(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            try:
                for _ in range(50):
                    self.wfile.write(b" ")
                    self.wfile.flush()
                    time.sleep(0.05)
            except OSError:
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Drip)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(local_byom, "_REQUEST_DEADLINE_SECONDS", 0.3)
    started = time.monotonic()
    try:
        with pytest.raises(LocalModelError):
            local_byom._request(server.server_port, "GET", "/v1/models")
        assert time.monotonic() - started < 2
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
