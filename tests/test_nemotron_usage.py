import json
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from omnix.config import Settings, load_settings, save_settings
from omnix.desktop_server import DesktopServer, Handler
from omnix.nemotron_usage import local_usage_kwargs
from omnix.providers import ModelClient, NVIDIA_NEMOTRON_MODEL, ProviderError
from omnix.task_service import TaskService, _settings_binding, _task_policy


@contextmanager
def serving(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def settings(endpoint="http://127.0.0.1:1234/v1", enabled=False):
    return Settings(provider="nemotron-local", model=NVIDIA_NEMOTRON_MODEL, base_url=endpoint,
                    nemotron_local_endpoint=endpoint, mode="SMART", allow_paid=True,
                    nemotron_local_usage_endpoint=endpoint if enabled else "",
                    nemotron_local_usage_model=NVIDIA_NEMOTRON_MODEL if enabled else "")


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("method", ["stream", "complete"])
def test_local_usage_wire_contract(enabled, method, monkeypatch):
    seen = []

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *args): pass

        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization")))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"data": [{"id": NVIDIA_NEMOTRON_MODEL}]}).encode())

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, self.headers.get("Authorization"), body))
            self.send_response(200)
            self.end_headers()
            if body.get("stream"):
                self.wfile.write(b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: {"choices":[],"usage":{"prompt_tokens":3,"completion_tokens":2}}\n\ndata: [DONE]\n\n')
            else:
                self.wfile.write(b'{"choices":[{"message":{"content":"ok"}}]}')

    monkeypatch.setattr("omnix.providers.get_secret", lambda *_: pytest.fail("credential accessed"))
    with serving(ThreadingHTTPServer(("127.0.0.1", 0), Fixture)) as server:
        endpoint = f"http://127.0.0.1:{server.server_port}/v1"
        result = getattr(ModelClient(settings(endpoint, enabled)), method)([{"role": "user", "content": "fixture"}])
    assert seen[0] == ("/v1/models", None)
    path, auth, body = seen[1]
    assert (path, auth) == ("/v1/chat/completions", None)
    assert "tools" not in body
    assert body.get("stream_options") == ({"include_usage": True} if enabled and method == "stream" else None)
    assert result["choices"][0]["message"]["content"] == "ok"
    if method == "stream":
        assert result["usage"] == {"prompt_tokens": 3, "completion_tokens": 2}


def test_usage_binding_and_transport_fail_closed():
    original = settings(enabled=True)
    assert local_usage_kwargs(original) == {"stream_options": {"include_usage": True}}
    for changed in (replace(original, nemotron_local_usage_model="other"),
                    replace(original, nemotron_local_usage_endpoint="http://127.0.0.1:1235/v1"),
                    replace(original, nemotron_local_usage_endpoint="")):
        with pytest.raises(ValueError):
            local_usage_kwargs(changed)
        with pytest.raises(ProviderError):
            ModelClient(changed)
    client = ModelClient(original)
    url = original.base_url + "/chat/completions"
    for options in (None, {}, {"include_usage": 1}, {"include_usage": False}, {"include_usage": True, "other": True}):
        body = {"model": NVIDIA_NEMOTRON_MODEL, "stream": True}
        if options is not None:
            body["stream_options"] = options
        with pytest.raises(ProviderError):
            client._require_local_nemotron_transport(url, {}, body)
    client._require_local_nemotron_transport(url, {}, {"model": NVIDIA_NEMOTRON_MODEL, "stream": True, "stream_options": {"include_usage": True}})
    with pytest.raises(ProviderError):
        ModelClient(replace(original, mode="FREE")).stream([])
    with pytest.raises(ProviderError):
        ModelClient(replace(original, allow_paid=False)).stream([])
    assert _settings_binding(original) != _settings_binding(settings())
    service = TaskService.__new__(TaskService)
    service.settings_provider = lambda: settings()
    with pytest.raises(RuntimeError, match="Provider configuration changed"):
        service._job_settings({"policy_json": json.dumps(_task_policy(original))})


def test_reviewed_usage_save_and_route_change(monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "test-only-ipc")
    monkeypatch.setattr("omnix.providers.ModelClient.list_models", lambda *_: pytest.fail("unexpected service request"))
    endpoint = "http://127.0.0.1:1234/v1"
    save_settings(settings(endpoint))
    with serving(DesktopServer(("127.0.0.1", 0), Handler)) as server:
        base = f"http://127.0.0.1:{server.server_port}"
        headers = {"Authorization": "Bearer test-only-ipc", "Origin": "tauri://localhost", "Content-Type": "application/json"}

        def post(path, body):
            request = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers=headers, method="POST")
            with urllib.request.urlopen(request, timeout=5) as response:  # nosec B310
                return json.load(response)

        body = {"endpoint": endpoint, "model": NVIDIA_NEMOTRON_MODEL, "enabled": True, "confirmed": True}
        for invalid in ({**body, "confirmed": False}, {**body, "enabled": 1}, {**body, "model": "other"},
                        {**body, "endpoint": "http://127.0.0.1:1235/v1"}):
            with pytest.raises(urllib.error.HTTPError):
                post("/v1/provider/nemotron-local/usage", invalid)
        assert post("/v1/provider/nemotron-local/usage", body)["connected"] is False
        assert load_settings().nemotron_local_usage_model == NVIDIA_NEMOTRON_MODEL
        post("/v1/provider/nemotron-local/endpoint", {"endpoint": endpoint, "alias": "other", "confirmed": True})
        assert not load_settings().nemotron_local_usage_endpoint
