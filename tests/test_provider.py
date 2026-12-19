import json
import threading
import pytest
from http.server import BaseHTTPRequestHandler, HTTPServer

from omnix.config import Settings
from omnix.providers import ModelClient, ProviderError


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        size = int(self.headers["Content-Length"])
        payload = json.loads(self.rfile.read(size))
        body = {"choices": [{"message": {"role": "assistant", "content": payload["messages"][-1]["content"]}}]}
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


def test_openai_compatible_provider(monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("TEST_PROVIDER_KEY", "test-key")
    monkeypatch.setattr("omnix.providers.PROVIDERS", {"test": __import__("omnix.providers", fromlist=["Provider"]).Provider("test", f"http://127.0.0.1:{server.server_port}", "TEST_PROVIDER_KEY")})
    try:
        client = ModelClient(Settings(provider="test", model="test-model"))
        result = client.complete([{"role": "user", "content": "hello"}])
        assert result["choices"][0]["message"]["content"] == "hello"
    finally:
        server.shutdown()


def test_worker_credential_override_does_not_open_shared_store(monkeypatch):
    monkeypatch.setattr("omnix.providers.get_secret", lambda _name: pytest.fail("worker opened credential store"))
    monkeypatch.setenv("NVIDIA_API_KEY", "unrelated-environment-value")
    client = ModelClient(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b"),
                         credential_override="selected-fixture-value")
    assert client.api_key == "selected-fixture-value"
    with pytest.raises(ProviderError, match="No credential configured"):
        ModelClient(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b"),
                    credential_override=None)


def test_nemotron_nim_preset_uses_official_openai_compatible_endpoint_and_is_not_free(monkeypatch):
    from omnix.providers import PROVIDERS
    assert PROVIDERS["nvidia"].base_url == "https://integrate.api.nvidia.com/v1"
    assert PROVIDERS["nvidia"].free_eligible is False
    monkeypatch.setenv("NVIDIA_API_KEY", "synthetic-not-a-real-credential")
    monkeypatch.setattr("omnix.providers.get_secret", lambda _name: None)
    captured = []
    monkeypatch.setattr(ModelClient, "_post", lambda self, url, body, _headers: captured.append((url, body)) or {"choices": []})
    client = ModelClient(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b", mode="SMART", allow_paid=True))
    client.complete([{"role": "user", "content": "synthetic"}])
    assert captured[0][0] == "https://integrate.api.nvidia.com/v1/chat/completions"
    assert captured[0][1]["model"] == "nvidia/nemotron-3-ultra-550b-a55b"


@pytest.mark.parametrize("method", ["complete", "stream"])
def test_nemotron_unverified_tool_calling_fails_before_network_request(monkeypatch, method):
    from omnix.providers import supports_tool_calling
    monkeypatch.setenv("NVIDIA_API_KEY", "synthetic-not-a-real-credential")
    monkeypatch.setattr("omnix.providers.get_secret", lambda _name: None)
    monkeypatch.setattr(ModelClient, "_post", lambda *_args, **_kwargs: pytest.fail("unverified tool payload reached provider"))
    client = ModelClient(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b", mode="SMART", allow_paid=True))
    assert not supports_tool_calling("nvidia", client.settings.model)
    assert not supports_tool_calling("nvidia", "nvidia/unreviewed-catalogue-model")
    with pytest.raises(ProviderError, match="not documented.*request was not sent"):
        if method == "complete":
            client.complete([{"role": "user", "content": "synthetic"}], tools=[{"type": "function", "function": {"name": "noop"}}])
        else:
            client.stream([{"role": "user", "content": "synthetic"}], tools=[{"type": "function", "function": {"name": "noop"}}])


@pytest.mark.parametrize(("ui_effort", "api_effort"), [("low", "none"), ("medium", "medium"), ("high", "high")])
def test_nemotron_reasoning_preference_maps_to_documented_nim_values(monkeypatch, ui_effort, api_effort):
    from omnix.providers import supports_reasoning_effort
    monkeypatch.setenv("NVIDIA_API_KEY", "synthetic-not-a-real-credential")
    monkeypatch.setattr("omnix.providers.get_secret", lambda _name: None)
    captured = []
    monkeypatch.setattr(ModelClient, "_post", lambda self, url, body, _headers: captured.append((url, body)) or {"choices": []})
    provider = "nvidia"
    model = "nvidia/nemotron-3-ultra-550b-a55b"
    assert supports_reasoning_effort(provider, model)
    assert not supports_reasoning_effort(provider, "nvidia/another-model")
    client = ModelClient(Settings(provider=provider, model=model, mode="SMART", allow_paid=True))
    client.complete([{"role": "user", "content": "synthetic"}], parameters={"reasoning_effort": ui_effort})
    assert captured[0][1]["reasoning_effort"] == api_effort


@pytest.mark.parametrize("method", ["complete", "stream"])
@pytest.mark.parametrize(("field", "value"), [
    ("temperature", 0), ("temperature", 1.01), ("temperature", True),
    ("temperature", float("nan")), ("top_p", 0), ("top_p", -0.1),
    ("top_p", 2), ("top_p", None),
])
def test_nemotron_rejects_undocumented_sampling_range_before_network(monkeypatch, method, field, value):
    monkeypatch.setenv("NVIDIA_API_KEY", "synthetic-not-a-real-credential")
    monkeypatch.setattr("omnix.providers.get_secret", lambda _name: None)
    monkeypatch.setattr(ModelClient, "_post", lambda *_args, **_kwargs: pytest.fail("invalid NVIDIA request reached network"))
    monkeypatch.setattr("urllib.request.build_opener", lambda *_args: pytest.fail("invalid NVIDIA stream reached network"))
    client = ModelClient(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b", mode="SMART", allow_paid=True))
    with pytest.raises(ProviderError, match=f"{field} must be greater than 0 and at most 1"):
        getattr(client, method)([{"role": "user", "content": "synthetic"}], parameters={field: value})


def test_nemotron_accepts_documented_sampling_bounds_without_changing_values(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "synthetic-not-a-real-credential")
    monkeypatch.setattr("omnix.providers.get_secret", lambda _name: None)
    captured = []
    monkeypatch.setattr(ModelClient, "_post", lambda _self, _url, body, _headers: captured.append(body) or {"choices": []})
    client = ModelClient(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b", mode="SMART", allow_paid=True))
    client.complete([{"role": "user", "content": "synthetic"}], parameters={"temperature": 1, "top_p": 0.1})
    assert captured[0]["temperature"] == 1 and captured[0]["top_p"] == 0.1


def test_provider_does_not_follow_redirects(monkeypatch):
    reached = threading.Event()

    class Destination(BaseHTTPRequestHandler):
        def do_GET(self):
            reached.set()
            self.send_response(200)
            self.end_headers()
        def log_message(self, *_):
            pass

    destination = HTTPServer(("127.0.0.1", 0), Destination)
    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{destination.server_port}/target")
            self.end_headers()
        def log_message(self, *_):
            pass

    source = HTTPServer(("127.0.0.1", 0), Redirect)
    threads = [threading.Thread(target=server.serve_forever, daemon=True) for server in (source, destination)]
    for thread in threads:
        thread.start()
    monkeypatch.setattr("omnix.providers.get_secret", lambda _: None)
    try:
        client = ModelClient(Settings(provider="omniroute", base_url=f"http://127.0.0.1:{source.server_port}", retry_limit=0))
        with pytest.raises(ProviderError, match="HTTP 302"):
            client.list_models()
        assert not reached.is_set()
    finally:
        for server in (source, destination):
            server.shutdown()
        for thread in threads:
            thread.join(2)
        for server in (source, destination):
            server.server_close()


def test_gpt_52_reasoning_effort_is_added_only_to_verified_direct_openai_route(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-not-a-real-credential")
    captured = []
    monkeypatch.setattr(ModelClient, "_post", lambda self, url, body, _headers: captured.append((url, body)) or {"choices": []})
    client = ModelClient(Settings(provider="openai", model="gpt-5.2", allow_paid=True, mode="SMART"))
    client.complete([{"role": "user", "content": "synthetic"}], parameters={"reasoning_effort": "high"})
    assert captured[0][0] == "https://api.openai.com/v1/chat/completions"
    assert captured[0][1]["reasoning_effort"] == "high"

    unsupported = ModelClient(Settings(provider="openai", model="gpt-4o", allow_paid=True, mode="SMART"))
    with pytest.raises(ProviderError, match="reasoning effort is unsupported"):
        unsupported.complete([{"role": "user", "content": "synthetic"}], parameters={"reasoning_effort": "high"})
    assert len(captured) == 1
    with pytest.raises(ProviderError, match="reasoning effort must be"):
        client.complete([{"role": "user", "content": "synthetic"}], parameters={"reasoning_effort": ["high"]})
