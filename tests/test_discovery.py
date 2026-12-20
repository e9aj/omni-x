import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from omnix.config import Settings
import pytest

from omnix.discovery import _is_explicitly_free, _verified_free_catalogue, as_omniroute_settings, choose_free_model, discover_omniroute, selected_free_models


class DiscoveryHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"data": [{"id": "free-coder", "free": True, "context_length": 32000}, {"id": "paid-model", "pricing": {"prompt": "1", "completion": "1"}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def test_discovery_only_selects_explicitly_free_models():
    server = HTTPServer(("127.0.0.1", 0), DiscoveryHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        settings = Settings(provider="omniroute", base_url=f"http://127.0.0.1:{server.server_port}/v1", request_timeout_seconds=2)
        result = discover_omniroute(settings)
        assert result.reachable is True
        assert [model["id"] for model in result.free_models] == ["free-coder"]
        assert choose_free_model(result, "agent tool calling")["id"] == "free-coder"
    finally:
        server.shutdown()


@pytest.mark.parametrize("model", [
    {"id": "paid:free-extra"},
    {"id": "unverified:free"},
    {"id": "paid", "free": False, "pricing": {"prompt": "0", "completion": "0"}},
    {"id": "paid-free", "pricing": {"prompt": "1", "completion": "0"}},
    {"id": "paid", "free": True, "pricing": {"prompt": "0", "completion": "0", "request": "0.01"}},
    {"id": "unknown", "pricing": {"unrelated": "0"}},
    {"id": "unknown", "pricing": {"prompt": "0"}},
    {"id": "unknown", "pricing": {"prompt": "NaN", "completion": "0"}},
    {"id": "unknown", "pricing": {"prompt": False, "completion": "0"}},
])
def test_free_discovery_rejects_ambiguous_or_conflicting_prices(model):
    assert not _is_explicitly_free(model)


def test_free_catalogue_rejects_ambiguous_and_invalid_identifiers():
    models = [{"id": "duplicate", "free": True}, {"id": "duplicate", "free": False},
              {"id": " padded", "free": True}, {"id": "bad\nname", "free": True},
              {"id": "x" * 201, "free": True}, {"id": "valid", "free": True}]
    assert _verified_free_catalogue(models) == [models[-1]]


def test_model_ranking_ignores_malformed_metadata():
    from omnix.discovery import Discovery

    rows = [{"id": "bad", "capabilities": ["tool_calling"], "context_length": "not a number"},
            {"id": "good", "capabilities": {"tool_calling": True}, "context_length": 4000},
            {"id": "invalid\nname", "capabilities": {"tool_calling": True}}]
    assert choose_free_model(Discovery("fixture", True, False, rows, rows), "code") == rows[1]
    assert choose_free_model(Discovery("fixture", True, False, rows, [rows[2]])) is None


def test_free_selection_refreshes_exact_gateway_catalogue(monkeypatch):
    from omnix.discovery import Discovery

    free = [{"id": "flagged"}, {"id": "other-free"}, {"id": "flagged"}]
    monkeypatch.setattr("omnix.discovery.discover_omniroute", lambda _: Discovery("local", True, False, free, free))
    settings = Settings(provider="omniroute", mode="FREE")
    assert selected_free_models(settings, "flagged") == ["flagged", "other-free"]
    with pytest.raises(ValueError, match="not advertised"):
        selected_free_models(settings, "forged-free")


def test_discovery_does_not_forward_credentials_on_redirect(monkeypatch):
    received = []

    class RedirectHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            received.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/credential-target")
            self.end_headers()

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), RedirectHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr("omnix.discovery.get_secret", lambda _: "synthetic-test-credential")
    try:
        result = discover_omniroute(Settings(provider="omniroute", base_url=f"http://127.0.0.1:{server.server_port}/v1"))
        assert not result.reachable
        assert received == ["/v1/models"]
        assert "synthetic-test-credential" not in str(result)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.parametrize("endpoint", ["https://user:secret@example.invalid/v1", "http://example.invalid/v1",
                                      "https://example.invalid/v1?token=secret"])
def test_invalid_discovery_endpoint_does_not_read_credentials(monkeypatch, endpoint):
    monkeypatch.setattr("omnix.discovery.get_secret", lambda _: pytest.fail("credential accessed"))
    result = discover_omniroute(Settings(provider="omniroute", base_url=endpoint))
    assert not result.reachable
    assert "secret" not in str(result)


def test_gateway_discovery_never_inherits_another_providers_endpoint(monkeypatch):
    from omnix import pinned_http

    calls = []

    class Transport:
        def __init__(self, url, hosts, timeout):
            calls.append((url, hosts))

        def request(self, *_args, **_kwargs):
            return 200, b'{"data": []}'

    monkeypatch.setattr(pinned_http, "PinnedHTTP", Transport)
    monkeypatch.setattr("omnix.discovery.get_secret", lambda _: "synthetic-fixture")
    other = Settings(provider="openai", base_url="https://other.example.invalid/v1")
    assert discover_omniroute(other).reachable
    assert calls == [("http://127.0.0.1:20128/v1/models", ("127.0.0.1",))]
    assert as_omniroute_settings(other).base_url == ""
    gateway = Settings(provider="omniroute", base_url="http://127.0.0.1:23456/v1")
    assert as_omniroute_settings(gateway).base_url == gateway.base_url
