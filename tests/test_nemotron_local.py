import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from omnix.config import Settings
from omnix.providers import ModelClient, NVIDIA_NEMOTRON_MODEL, PROVIDERS, Provider, ProviderError, supports_tool_calling
from omnix.routing import Router


def test_local_nemotron_pins_endpoint_and_never_uses_credentials(monkeypatch):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization")))
            payload = json.dumps({"data": [{"id": NVIDIA_NEMOTRON_MODEL}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            # Consume the request before closing the connection. Windows can
            # reset a socket with unread request bytes during fixture teardown.
            body = self.rfile.read(int(self.headers["Content-Length"]))
            assert json.loads(body)["messages"][0]["content"] == "hello"
            seen.append((self.path, self.headers.get("Authorization")))
            payload = json.dumps({"choices": [{"message": {"role": "assistant", "content": "ok"}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        endpoint = f"http://127.0.0.1:{server.server_port}/v1"
        monkeypatch.setitem(PROVIDERS, "nemotron-local", Provider("nemotron-local", endpoint, ""))
        monkeypatch.setattr("omnix.providers.get_secret", lambda *_: pytest.fail("credential accessed"))
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
        settings = Settings(provider="nemotron-local", model=NVIDIA_NEMOTRON_MODEL, mode="SMART", allow_paid=True)
        client = ModelClient(settings)
        assert client.list_models()[0]["id"] == NVIDIA_NEMOTRON_MODEL
        assert client.complete([{"role": "user", "content": "hello"}])["choices"][0]["message"]["content"] == "ok"
        assert seen == [("/v1/models", None), ("/v1/models", None), ("/v1/chat/completions", None)]
        assert not supports_tool_calling("nemotron-local", NVIDIA_NEMOTRON_MODEL)
        with pytest.raises(ProviderError):
            client.complete([{"role": "user", "content": "hello"}], tools=[{"type": "function"}])
        with pytest.raises(ProviderError):
            ModelClient(Settings(provider="nemotron-local", model=NVIDIA_NEMOTRON_MODEL, base_url="https://example.org/v1"))
        with pytest.raises(ProviderError):
            Router(Settings(provider="nemotron-local", model=NVIDIA_NEMOTRON_MODEL, mode="FREE")).complete([{"role": "user", "content": "hello"}])
        assert len(seen) == 3
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.parametrize("method", ["complete", "stream"])
def test_local_nemotron_missing_reviewed_model_never_sends_content(monkeypatch, method):
    client = ModelClient(Settings(provider="nemotron-local", model=NVIDIA_NEMOTRON_MODEL, mode="SMART", allow_paid=True))
    monkeypatch.setattr(client, "list_models", lambda: [{"id": "another-model"}])
    monkeypatch.setattr(client, "_post", lambda *_: pytest.fail("content sent"))
    monkeypatch.setattr("urllib.request.build_opener", lambda *_: pytest.fail("stream sent"))
    with pytest.raises(ProviderError, match="does not list the reviewed Nemotron model"):
        getattr(client, method)([{"role": "user", "content": "synthetic private text"}])


@pytest.mark.parametrize("method", ["complete", "stream"])
def test_local_nemotron_requires_paid_authorisation_before_any_request(monkeypatch, method):
    settings = Settings(provider="nemotron-local", model=NVIDIA_NEMOTRON_MODEL, mode="SMART", allow_paid=False)
    client = ModelClient(settings)
    monkeypatch.setattr(client, "list_models", lambda: pytest.fail("catalogue requested"))
    monkeypatch.setattr("urllib.request.build_opener", lambda *_: pytest.fail("transport reached"))
    with pytest.raises(ProviderError, match="paid-use authorisation"):
        getattr(client, method)([{"role": "user", "content": "synthetic"}])
    monkeypatch.setattr("omnix.routing.ModelClient", lambda *_: pytest.fail("provider accessed"))
    with pytest.raises(ProviderError, match="paid inference requires"):
        Router(settings).complete([{"role": "user", "content": "synthetic"}])


def test_local_nemotron_refuses_redirect_and_invalid_catalogue(monkeypatch):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            seen.append(self.path)
            if len(seen) == 1:
                self.send_response(302)
                self.send_header("Location", "/unexpected")
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"data":[{"id":"duplicate"},{"id":"duplicate"}]}')

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        endpoint = f"http://127.0.0.1:{server.server_port}/v1"
        monkeypatch.setitem(PROVIDERS, "nemotron-local", Provider("nemotron-local", endpoint, ""))
        client = ModelClient(Settings(provider="nemotron-local", model=NVIDIA_NEMOTRON_MODEL, mode="SMART"))
        with pytest.raises(ProviderError, match="HTTP 302"):
            client.list_models()
        with pytest.raises(ProviderError, match="catalogue response is invalid"):
            client.list_models()
        assert seen == ["/v1/models", "/v1/models"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
