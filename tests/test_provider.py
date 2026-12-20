import json
import io
import threading
import pytest
from http.server import BaseHTTPRequestHandler, HTTPServer

from omnix.config import Settings
from omnix.providers import ModelClient, Provider, ProviderError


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
        client = ModelClient(Settings(provider="test", model="test-model", allow_paid=True))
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


@pytest.fixture
def mock_hosted_protocol_admission(monkeypatch):
    # Protocol-only tests below replace transport with mocks or loopback fixtures.
    # Production admission remains covered by separate unpatched tests.
    monkeypatch.setattr(ModelClient, "_require_inference_admission", lambda _self: None)


def test_nemotron_nim_preset_uses_official_openai_compatible_endpoint_and_is_not_free(monkeypatch, mock_hosted_protocol_admission):
    from omnix.providers import PROVIDERS
    assert PROVIDERS["nvidia"].base_url == "https://integrate.api.nvidia.com/v1"
    assert PROVIDERS["nvidia"].free_eligible is False
    monkeypatch.setenv("NVIDIA_API_KEY", "synthetic-not-a-real-credential")
    monkeypatch.setattr("omnix.providers.get_secret", lambda _name: None)
    captured = []
    monkeypatch.setattr(ModelClient, "_post", lambda self, url, body, _headers: captured.append((url, body)) or {"choices": [{"message": {"role": "assistant", "content": "Synthetic response"}}]})
    client = ModelClient(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b", mode="SMART", allow_paid=True))
    client.complete([{"role": "user", "content": "synthetic"}])
    assert captured[0][0] == "https://integrate.api.nvidia.com/v1/chat/completions"
    assert captured[0][1]["model"] == "nvidia/nemotron-3-ultra-550b-a55b"


def test_nvidia_unreviewed_catalogue_model_fails_before_credentials_or_network(monkeypatch):
    monkeypatch.setattr("omnix.providers.get_secret", lambda _name: pytest.fail("unreviewed model opened credential store"))
    monkeypatch.setattr("omnix.providers.urllib.request.build_opener", lambda *_args: pytest.fail("unreviewed model reached network"))
    with pytest.raises(ProviderError, match="reviewed Nemotron 3 Ultra"):
        ModelClient(Settings(provider="nvidia", model="nvidia/unreviewed-model", mode="SMART", allow_paid=True))


def test_nvidia_read_only_catalogue_rejects_malformed_or_duplicate_models(monkeypatch):
    client = ModelClient(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b"),
                         credential_override="synthetic-local-fixture")
    requests = []
    def response(_self, url, _headers):
        requests.append(url)
        return {"data": [{"id": "nvidia/nemotron-3-ultra-550b-a55b"}]}
    monkeypatch.setattr(ModelClient, "_request_json", response)
    assert client.list_models() == [{"id": "nvidia/nemotron-3-ultra-550b-a55b"}]
    assert requests == ["https://integrate.api.nvidia.com/v1/models"]
    monkeypatch.setattr(ModelClient, "_request_json", lambda *_args: {})
    with pytest.raises(ProviderError, match="catalogue response is invalid"):
        client.list_models()
    for rows in ({"id": "not-a-list"}, [{"id": "valid"}, {"id": "valid"}],
                 [{"id": "bad\nmodel"}], [{"id": "x" * 201}], ["not-a-model"],
                 [{"id": str(index)} for index in range(201)]):
        monkeypatch.setattr(ModelClient, "_request_json", lambda *_args, rows=rows: {"data": rows})
        with pytest.raises(ProviderError, match="catalogue response is invalid"):
            client.list_models()


def test_nemotron_normalises_runtime_and_council_text_roles_without_changing_source(monkeypatch, mock_hosted_protocol_admission):
    monkeypatch.setenv("NVIDIA_API_KEY", "synthetic-not-a-real-credential")
    monkeypatch.setattr("omnix.providers.get_secret", lambda _name: None)
    captured = []
    monkeypatch.setattr(ModelClient, "_post", lambda _self, _url, body, _headers: captured.append(body) or {"choices": [{"message": {"role": "assistant", "content": "Synthetic response"}}]})
    client = ModelClient(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b", mode="SMART", allow_paid=True))
    runtime = [{"role": "system", "content": "Policy"}, {"role": "system", "content": "Style"},
               {"role": "system", "content": "Reviewed skill"}, {"role": "user", "content": "First"},
               {"role": "assistant", "content": "Answer"}, {"role": "user", "content": "Follow-up"}]
    original = [dict(item) for item in runtime]
    client.complete(runtime)
    assert runtime == original
    assert captured[0]["messages"] == [
        {"role": "system", "content": "Policy\n\nStyle\n\nReviewed skill"},
        {"role": "user", "content": "First"}, {"role": "assistant", "content": "Answer"},
        {"role": "user", "content": "Follow-up"},
    ]
    client.complete([{"role": "system", "content": "Citation policy"},
                     {"role": "user", "content": "Question"},
                     {"role": "user", "content": "Approved excerpts"}])
    assert captured[1]["messages"] == [
        {"role": "system", "content": "Citation policy"},
        {"role": "user", "content": "Question\n\nApproved excerpts"},
    ]


@pytest.mark.parametrize("invalid", [
    [{"role": "context", "content": "Unverified context"}, {"role": "user", "content": "Question"}],
    [{"role": "tool", "content": "hidden tool result"}, {"role": "user", "content": "Question"}],
    [{"role": "user", "content": "Question", "tool_calls": []}],
    [{"role": "user", "content": ["non-text"]}],
    [{"role": "user", "content": "Question"}, {"role": "system", "content": "Late instruction"}],
    [{"role": "assistant", "content": "Answer"}, {"role": "user", "content": "Question"}],
    [{"role": "user", "content": "Question"}, {"role": "assistant", "content": "Answer"}],
])
@pytest.mark.parametrize("method", ["complete", "stream"])
def test_nemotron_rejects_unsupported_message_history_before_transport(monkeypatch, invalid, method, mock_hosted_protocol_admission):
    monkeypatch.setenv("NVIDIA_API_KEY", "synthetic-not-a-real-credential")
    monkeypatch.setattr("omnix.providers.get_secret", lambda _name: None)
    monkeypatch.setattr(ModelClient, "_post", lambda *_args, **_kwargs: pytest.fail("invalid NVIDIA request reached network"))
    monkeypatch.setattr("urllib.request.build_opener", lambda *_args: pytest.fail("invalid NVIDIA stream reached network"))
    client = ModelClient(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b", mode="SMART", allow_paid=True))
    with pytest.raises(ProviderError, match="NVIDIA"):
        getattr(client, method)(invalid)


@pytest.mark.parametrize("messages", [
    [{"role": "user", "content": "word"}] * 201,
    [{"role": "user", "content": "x" * 1_000_001}],
])
def test_nemotron_rejects_unbounded_message_history_before_transport(monkeypatch, messages, mock_hosted_protocol_admission):
    monkeypatch.setenv("NVIDIA_API_KEY", "synthetic-not-a-real-credential")
    monkeypatch.setattr("omnix.providers.get_secret", lambda _name: None)
    monkeypatch.setattr(ModelClient, "_post", lambda *_args, **_kwargs: pytest.fail("unbounded NVIDIA request reached network"))
    client = ModelClient(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b", mode="SMART", allow_paid=True))
    with pytest.raises(ProviderError, match="NVIDIA"):
        client.complete(messages)


def test_nemotron_stream_normalises_council_roles_without_network(monkeypatch, mock_hosted_protocol_admission):
    monkeypatch.setenv("NVIDIA_API_KEY", "synthetic-not-a-real-credential")
    monkeypatch.setattr("omnix.providers.get_secret", lambda _name: None)
    captured = []
    class Response:
        def __init__(self):
            self.source = io.BytesIO(b'data: {"choices":[{"index":0,"delta":{"content":"done"}}]}\n\ndata: [DONE]\n\n')
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def readline(self, limit): return self.source.readline(limit)
    class Opener:
        def open(self, request, **_kwargs):
            captured.append(json.loads(request.data))
            return Response()
    monkeypatch.setattr("urllib.request.build_opener", lambda *_args: Opener())
    client = ModelClient(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b", mode="SMART", allow_paid=True))
    result = client.stream([{"role": "system", "content": "Policy"},
                            {"role": "user", "content": "Question"},
                            {"role": "user", "content": "Approved excerpts"}])
    assert captured[0]["messages"][-1] == {"role": "user", "content": "Question\n\nApproved excerpts"}
    assert result["choices"][0]["message"]["content"] == "done"


@pytest.mark.parametrize("payload", [
    {"choices": [], "tool_calls": []},
    {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": []}}]},
    {"choices": [{"message": {"role": "assistant", "content": "", "function_call": {}}}]},
    {"choices": [{"message": {"role": "assistant", "content": ""}, "finish_reason": "tool_calls"}]},
])
def test_nemotron_rejects_unsolicited_tool_response_before_runtime(monkeypatch, payload, mock_hosted_protocol_admission):
    monkeypatch.setenv("NVIDIA_API_KEY", "synthetic-not-a-real-credential")
    monkeypatch.setattr("omnix.providers.get_secret", lambda _name: None)
    monkeypatch.setattr(ModelClient, "_post", lambda *_args, **_kwargs: payload)
    client = ModelClient(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b", mode="SMART", allow_paid=True))
    with pytest.raises(ProviderError, match="no tool was executed"):
        client.complete([{"role": "user", "content": "Question"}])


@pytest.mark.parametrize("part", [
    {"choices": [{"index": 1, "delta": {"tool_calls": []}}]},
    {"choices": [{"index": 0, "delta": {"function_call": {}}}]},
    {"choices": [{"index": 0, "message": {"tool_calls": []}}]},
    {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
    {"choices": [], "tool_calls": []},
])
def test_nemotron_rejects_unsolicited_sse_tool_delta_even_on_secondary_choice(monkeypatch, part, mock_hosted_protocol_admission):
    monkeypatch.setenv("NVIDIA_API_KEY", "synthetic-not-a-real-credential")
    monkeypatch.setattr("omnix.providers.get_secret", lambda _name: None)
    class Response:
        def __init__(self):
            self.source = io.BytesIO(("data: " + json.dumps(part) + "\n\ndata: [DONE]\n\n").encode())
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def readline(self, limit): return self.source.readline(limit)
    class Opener:
        def open(self, _request, **_kwargs): return Response()
    monkeypatch.setattr("urllib.request.build_opener", lambda *_args: Opener())
    client = ModelClient(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b", mode="SMART", allow_paid=True))
    with pytest.raises(ProviderError, match="no tool was executed"):
        client.stream([{"role": "user", "content": "Question"}])


@pytest.mark.parametrize("method", ["complete", "stream"])
def test_nemotron_unverified_tool_calling_fails_before_network_request(monkeypatch, method, mock_hosted_protocol_admission):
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
def test_nemotron_reasoning_preference_maps_to_documented_nim_values(monkeypatch, ui_effort, api_effort, mock_hosted_protocol_admission):
    from omnix.providers import supports_reasoning_effort
    monkeypatch.setenv("NVIDIA_API_KEY", "synthetic-not-a-real-credential")
    monkeypatch.setattr("omnix.providers.get_secret", lambda _name: None)
    captured = []
    monkeypatch.setattr(ModelClient, "_post", lambda self, url, body, _headers: captured.append((url, body)) or {"choices": [{"message": {"role": "assistant", "content": "Synthetic response"}}]})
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
def test_nemotron_rejects_undocumented_sampling_range_before_network(monkeypatch, method, field, value, mock_hosted_protocol_admission):
    monkeypatch.setenv("NVIDIA_API_KEY", "synthetic-not-a-real-credential")
    monkeypatch.setattr("omnix.providers.get_secret", lambda _name: None)
    monkeypatch.setattr(ModelClient, "_post", lambda *_args, **_kwargs: pytest.fail("invalid NVIDIA request reached network"))
    monkeypatch.setattr("urllib.request.build_opener", lambda *_args: pytest.fail("invalid NVIDIA stream reached network"))
    client = ModelClient(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b", mode="SMART", allow_paid=True))
    with pytest.raises(ProviderError, match=f"{field} must be greater than 0 and at most 1"):
        getattr(client, method)([{"role": "user", "content": "synthetic"}], parameters={field: value})


def test_nemotron_accepts_documented_sampling_bounds_without_changing_values(monkeypatch, mock_hosted_protocol_admission):
    monkeypatch.setenv("NVIDIA_API_KEY", "synthetic-not-a-real-credential")
    monkeypatch.setattr("omnix.providers.get_secret", lambda _name: None)
    captured = []
    monkeypatch.setattr(ModelClient, "_post", lambda _self, _url, body, _headers: captured.append(body) or {"choices": [{"message": {"role": "assistant", "content": "Synthetic response"}}]})
    client = ModelClient(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b", mode="SMART", allow_paid=True))
    client.complete([{"role": "user", "content": "synthetic"}], parameters={"temperature": 1, "top_p": 0.1})
    assert captured[0]["temperature"] == 1 and captured[0]["top_p"] == 0.1


@pytest.mark.parametrize("status", [0, 202, 429, 500])
def test_nemotron_ambiguous_hosted_completion_is_never_replayed(monkeypatch, status, mock_hosted_protocol_admission):
    requests = []

    class AmbiguousCompletion(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append((self.path, self.rfile.read(int(self.headers["Content-Length"]))))
            if status == 0:
                self.connection.close()
                return
            data = b"{}"
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), AmbiguousCompletion)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setitem(__import__("omnix.providers", fromlist=["PROVIDERS"]).PROVIDERS,
                        "nvidia", Provider("nvidia", f"http://127.0.0.1:{server.server_port}/v1", "NVIDIA_API_KEY"))
    try:
        client = ModelClient(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b",
                                      mode="SMART", allow_paid=True, retry_limit=3),
                             credential_override="synthetic-local-fixture")
        with pytest.raises(ProviderError, match="outcome unconfirmed and request was not replayed"):
            client.complete([{"role": "user", "content": "synthetic local request"}])
        assert len(requests) == 1
        assert requests[0][0] == "/v1/chat/completions"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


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
