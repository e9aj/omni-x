import json
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from omnix.config import Settings, load_settings, save_settings
from omnix.desktop_server import DesktopServer, Handler
from omnix.nemotron_catalogue import catalogue_models
from omnix.nemotron_endpoint import local_nemotron_wire_model, validate_nemotron_alias
from omnix.providers import ModelClient, NVIDIA_NEMOTRON_MODEL, ProviderError
from omnix.task_service import _settings_binding


@contextmanager
def fixture_server(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def local_settings(endpoint, alias="ultra-local"):
    return Settings(provider="nemotron-local", model=NVIDIA_NEMOTRON_MODEL,
                    base_url=endpoint, nemotron_local_endpoint=endpoint,
                    nemotron_local_alias=alias, nemotron_local_alias_endpoint=endpoint if alias else "",
                    mode="SMART", allow_paid=True)


@pytest.mark.parametrize("value", ["http://evil", "x//y", "../x", "bad id", "x\n", "a" * 201, "x:"])
def test_alias_is_a_bounded_identifier(value):
    with pytest.raises(ValueError):
        validate_nemotron_alias(value)


@pytest.mark.parametrize("method", ["complete", "stream"])
def test_local_alias_is_rechecked_before_each_inference(monkeypatch, method):
    seen = []
    advertised = ["ultra-local"]

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            seen.append(("GET", self.path, self.headers.get("Authorization")))
            data = json.dumps({"data": [{"id": value} for value in advertised]}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(("POST", self.path, self.headers.get("Authorization"), body))
            self.send_response(200)
            self.end_headers()
            if body.get("stream"):
                self.wfile.write(b'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')
            else:
                self.wfile.write(b'{"choices":[{"message":{"role":"assistant","content":"ok"}}]}')

    with fixture_server(ThreadingHTTPServer(("127.0.0.1", 0), Fixture)) as server:
        endpoint = f"http://127.0.0.1:{server.server_port}/v1"
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
        monkeypatch.setattr("omnix.providers.get_secret", lambda *_: pytest.fail("credential accessed"))
        client = ModelClient(local_settings(endpoint))
        result = getattr(client, method)([{"role": "user", "content": "fixture"}])
        assert result["choices"][0]["message"]["content"] == "ok"
        assert seen[0] == ("GET", "/v1/models", None)
        assert seen[1][:3] == ("POST", "/v1/chat/completions", None)
        assert seen[1][3]["model"] == "ultra-local"
        assert "tools" not in seen[1][3]
        advertised[:] = ["different"]
        with pytest.raises(ProviderError, match="does not list"):
            getattr(client, method)([{"role": "user", "content": "fixture"}])
        assert len(seen) == 3
        with pytest.raises(ProviderError):
            getattr(client, method)([{"role": "user", "content": "fixture"}], tools=[{"type": "function"}])
        assert len(seen) == 3


def test_alias_binding_and_policy_are_fail_closed():
    endpoint = "http://127.0.0.1:1234/v1"
    settings = local_settings(endpoint)
    original = _settings_binding(settings)
    assert local_nemotron_wire_model(settings) == "ultra-local"
    settings.nemotron_local_alias = "other"
    assert _settings_binding(settings) != original
    settings.nemotron_local_alias_endpoint = "http://127.0.0.1:1235/v1"
    with pytest.raises(ProviderError, match="different endpoint"):
        ModelClient(settings)
    with pytest.raises(RuntimeError):
        _settings_binding(settings)
    for mode, allow in [("FREE", True), ("SMART", False)]:
        blocked = local_settings(endpoint)
        blocked.mode, blocked.allow_paid = mode, allow
        client = ModelClient(blocked)
        with pytest.raises(ProviderError):
            client.complete([{"role": "user", "content": "fixture"}])


def test_alias_catalogue_is_unverified_and_does_not_claim_tools():
    models = catalogue_models("nemotron-local", [{"id": "other"}, {"id": "ultra-local", "max_model_len": 8192}],
                              local_model="ultra-local")
    assert models == [{"id": NVIDIA_NEMOTRON_MODEL, "owned_by": "Owner-declared alias (identity unverified)",
                       "free": False, "context_length": 8192, "capabilities": {}}]


def test_reviewed_alias_persistence_and_endpoint_change(monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "test-only-ipc")
    monkeypatch.setattr("omnix.providers.ModelClient.list_models", lambda *_: pytest.fail("unexpected catalogue request"))
    endpoint = "http://127.0.0.1:1234/v1"
    save_settings(local_settings(endpoint, ""))
    with fixture_server(DesktopServer(("127.0.0.1", 0), Handler)) as server:
        base = f"http://127.0.0.1:{server.server_port}"
        headers = {"Authorization": "Bearer test-only-ipc", "Origin": "tauri://localhost", "Content-Type": "application/json"}

        def post(body):
            request = urllib.request.Request(base + "/v1/provider/nemotron-local/endpoint",
                                             data=json.dumps(body).encode(), headers=headers, method="POST")
            with urllib.request.urlopen(request, timeout=5) as response:  # nosec B310
                return json.load(response)

        for body in [{"endpoint": endpoint, "alias": "ultra-local", "confirmed": False},
                     {"endpoint": "http://127.0.0.1:1235/v1", "alias": "ultra-local", "confirmed": True}]:
            with pytest.raises(urllib.error.HTTPError):
                post(body)
        assert post({"endpoint": endpoint, "alias": "ultra-local", "confirmed": True})["alias"] == "ultra-local"
        assert load_settings().nemotron_local_alias_endpoint == endpoint
        post({"endpoint": "http://127.0.0.1:1235/v1"})
        assert load_settings().nemotron_local_alias == ""
        assert load_settings().nemotron_local_alias_endpoint == ""
