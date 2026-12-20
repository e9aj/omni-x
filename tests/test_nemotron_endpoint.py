import json
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from omnix.config import Settings, load_settings, save_settings
from omnix.desktop_server import DesktopServer, Handler
from omnix.nemotron_endpoint import validate_nemotron_endpoint
from omnix.providers import ModelClient, NVIDIA_NEMOTRON_MODEL, ProviderError


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8000/v1",
    "http://127.0.0.2:65535/v1",
    "http://[::1]:1/v1",
])
def test_numeric_loopback_only(url):
    assert validate_nemotron_endpoint(url) == url


@pytest.mark.parametrize("url", [
    None, 42, "", "http://localhost:8000/v1", "http://127.1:8000/v1",
    "http://2130706433:8000/v1", "http://127.0.0.01:8000/v1",
    "http://192.168.1.1:8000/v1", "http://[::]:8000/v1",
    "https://127.0.0.1:8000/v1", "http://127.0.0.1/v1",
    "http://127.0.0.1:0/v1", "http://127.0.0.1:65536/v1",
    "http://127.0.0.1:08000/v1", "http://user@127.0.0.1:8000/v1",
    "http://127.0.0.1:8000/v1?key=x", "http://127.0.0.1:8000/v1#x",
    "http://127.0.0.1:8000/v1/", "http://127.0.0.1:8000/v1/../admin",
    "http://127.0.0.1:8000/v1%2fmodels", "http://127.0.0.1:8000/v1\n",
])
def test_invalid_endpoint_rejected(url):
    with pytest.raises(ValueError):
        validate_nemotron_endpoint(url)


@contextmanager
def running(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_configured_endpoint_transport_is_pinned_and_free_blocks(monkeypatch):
    seen = []

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization")))
            payload = json.dumps({"data": [{"id": NVIDIA_NEMOTRON_MODEL}]}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, self.headers.get("Authorization")))
            if body.get("stream"):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n')
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"choices":[{"message":{"role":"assistant","content":"ok"}}]}')

    monkeypatch.setattr("omnix.providers.get_secret", lambda *_: pytest.fail("credential accessed"))
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    with running(ThreadingHTTPServer(("127.0.0.1", 0), Fixture)) as server:
        endpoint = f"http://127.0.0.1:{server.server_port}/v1"
        settings = Settings(provider="nemotron-local", model=NVIDIA_NEMOTRON_MODEL,
                            nemotron_local_endpoint=endpoint, mode="SMART", allow_paid=True)
        client = ModelClient(settings)
        assert client.list_models()[0]["id"] == NVIDIA_NEMOTRON_MODEL
        messages = [{"role": "user", "content": "hello"}]
        assert client.complete(messages)["choices"][0]["message"]["content"] == "ok"
        assert client.stream(messages)["choices"][0]["message"]["content"] == "ok"
        assert seen == [("/v1/models", None), ("/v1/models", None), ("/v1/chat/completions", None),
                        ("/v1/models", None), ("/v1/chat/completions", None)]
        with pytest.raises(ProviderError):
            client._request_json(endpoint + "/models", {"Authorization": "Bearer fixture"})
        with pytest.raises(ProviderError):
            client._request_json("http://127.0.0.1:1/v1/models", {})
        with pytest.raises(ProviderError):
            client._request_json(endpoint + "/chat/completions", {}, {"model": NVIDIA_NEMOTRON_MODEL, "tools": []})
        settings.mode = "FREE"
        with pytest.raises(ProviderError, match="Strict Free"):
            client.list_models()
        with pytest.raises(ProviderError, match="Strict Free"):
            client.complete(messages)
        with pytest.raises(ProviderError, match="Strict Free"):
            client._request_json(endpoint + "/models", {})
        assert len(seen) == 5


def test_endpoint_review_persists_without_network_and_survives_provider_switch(monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "test-only-ipc")
    monkeypatch.setattr("omnix.providers.ModelClient.list_models", lambda *_: pytest.fail("unexpected catalogue request"))
    save_settings(Settings(provider="nemotron-local", model=NVIDIA_NEMOTRON_MODEL, mode="SMART"))
    with running(DesktopServer(("127.0.0.1", 0), Handler)) as server:
        base = f"http://127.0.0.1:{server.server_port}"
        headers = {"Authorization": "Bearer test-only-ipc", "Origin": "tauri://localhost", "Content-Type": "application/json"}

        def post(path, body, authenticated=True):
            request = urllib.request.Request(base + path, data=json.dumps(body).encode(),
                                             headers=headers if authenticated else {}, method="POST")
            with urllib.request.urlopen(request, timeout=5) as response:  # nosec B310
                return json.load(response)

        endpoint = "http://127.0.0.1:19432/v1"
        path = "/v1/provider/nemotron-local/endpoint"
        with pytest.raises(urllib.error.HTTPError) as denied:
            post(path, {"endpoint": endpoint}, False)
        assert denied.value.code in {401, 403}
        with pytest.raises(urllib.error.HTTPError) as invalid:
            post(path, {"endpoint": "http://localhost:19432/v1"})
        assert invalid.value.code == 400
        assert post(path, {"endpoint": endpoint}) == {"endpoint": endpoint, "saved": True, "connected": False}
        assert load_settings().base_url == endpoint
        post("/v1/settings", {"provider": "omniroute"})
        assert load_settings().nemotron_local_endpoint == endpoint
        post("/v1/settings", {"provider": "nemotron-local"})
        assert load_settings().base_url == endpoint
        with pytest.raises(urllib.error.HTTPError):
            post("/v1/settings", {"mode": "FREE"})
        assert load_settings().mode == "SMART"
