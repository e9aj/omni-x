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
from omnix.nemotron_thinking import local_thinking_kwargs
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


def settings(endpoint="http://127.0.0.1:1234/v1", mode="default"):
    return Settings(provider="nemotron-local", model=NVIDIA_NEMOTRON_MODEL, base_url=endpoint,
                    nemotron_local_endpoint=endpoint, mode="SMART", allow_paid=True,
                    nemotron_local_thinking=mode,
                    nemotron_local_thinking_endpoint=endpoint if mode != "default" else "",
                    nemotron_local_thinking_model=NVIDIA_NEMOTRON_MODEL if mode != "default" else "")


@pytest.mark.parametrize("method", ["complete", "stream"])
@pytest.mark.parametrize("mode", ["default", "on", "off"])
def test_local_thinking_wire_contract(method, mode, monkeypatch):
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
                self.wfile.write(b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n')
            else:
                self.wfile.write(b'{"choices":[{"message":{"content":"ok"}}]}')
    with serving(ThreadingHTTPServer(("127.0.0.1", 0), Fixture)) as server:
        endpoint = f"http://127.0.0.1:{server.server_port}/v1"
        monkeypatch.setattr("omnix.providers.get_secret", lambda *_: pytest.fail("credential accessed"))
        client = ModelClient(settings(endpoint, mode))
        result = getattr(client, method)([{"role": "user", "content": "fixture"}])
        assert result["choices"][0]["message"]["content"] == "ok"
        assert seen[0] == ("/v1/models", None)
        path, auth, body = seen[1]
        assert (path, auth) == ("/v1/chat/completions", None)
        assert "tools" not in body
        if mode == "default":
            assert "chat_template_kwargs" not in body
        else:
            assert body["chat_template_kwargs"] == {"enable_thinking": mode == "on"}


def test_thinking_binding_rejects_changed_routes_and_transport():
    original = settings(mode="on")
    binding = _settings_binding(original)
    assert binding != _settings_binding(replace(original, nemotron_local_thinking="off"))
    for changed in (replace(original, nemotron_local_endpoint="http://127.0.0.1:1235/v1", base_url="http://127.0.0.1:1235/v1"),
                    replace(original, nemotron_local_alias="other", nemotron_local_alias_endpoint=original.base_url),
                    replace(original, nemotron_local_thinking="default")):
        with pytest.raises(ValueError):
            local_thinking_kwargs(changed)
        with pytest.raises(ProviderError):
            ModelClient(changed)
    client = ModelClient(original)
    url = original.base_url + "/chat/completions"
    for kwargs in ({}, {"enable_thinking": 1}, {"enable_thinking": False}, {"enable_thinking": True, "other": True}):
        with pytest.raises(ProviderError):
            client._require_local_nemotron_transport(url, {}, {"model": NVIDIA_NEMOTRON_MODEL, "chat_template_kwargs": kwargs})
    original.nemotron_local_thinking = "off"
    original.nemotron_local_alias = "other"
    original.nemotron_local_alias_endpoint = original.base_url
    original.nemotron_local_thinking_model = "other"
    with pytest.raises(ProviderError, match="route changed"):
        client._require_local_nemotron_transport(url, {}, {"model": NVIDIA_NEMOTRON_MODEL, "chat_template_kwargs": {"enable_thinking": False}})


def test_queued_task_rejects_changed_thinking_setting():
    queued = settings(mode="on")
    current = replace(queued, nemotron_local_thinking="off")
    service = TaskService.__new__(TaskService)
    service.settings_provider = lambda: current
    row = {"policy_json": json.dumps(_task_policy(queued))}
    with pytest.raises(RuntimeError, match="Provider configuration changed"):
        service._job_settings(row)
    current = queued
    assert service._job_settings(row).nemotron_local_thinking == "on"


def test_reviewed_setting_persists_and_route_change_clears(monkeypatch):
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
        body = {"endpoint": endpoint, "model": NVIDIA_NEMOTRON_MODEL, "thinking": "on", "confirmed": True}
        for invalid in ({**body, "confirmed": False}, {**body, "model": "other"},
                        {**body, "endpoint": "http://127.0.0.1:1235/v1"}, {**body, "thinking": "unknown"}):
            with pytest.raises(urllib.error.HTTPError):
                post("/v1/provider/nemotron-local/thinking", invalid)
        assert post("/v1/provider/nemotron-local/thinking", body)["connected"] is False
        assert load_settings().nemotron_local_thinking == "on"
        post("/v1/provider/nemotron-local/endpoint", {"endpoint": endpoint, "alias": "other", "confirmed": True})
        assert load_settings().nemotron_local_thinking == "default"
        assert load_settings().nemotron_local_thinking_model == ""
