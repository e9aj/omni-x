import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from omnix.federation_probe import FederationProbeError, discover_local_agents


def test_authenticated_discovery_uses_only_approved_loopback_request():
    seen = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization")))
            body = b'{"data":[{"id":"openclaw/default"}]}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def log_message(self, *_args):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        approvals = []
        result = discover_local_agents(kind="openclaw", port=server.server_port,
            credential="synthetic-gateway-key", approve=lambda action: approvals.append(action) or True)
        assert result == ["openclaw/default"]
        assert seen == [("/v1/models", "Bearer synthetic-gateway-key")]
        assert len(approvals) == 1 and str(server.server_port) in approvals[0]
        assert "synthetic-gateway-key" not in approvals[0]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


class Response:
    status = 200
    def __init__(self, data):
        self.data = data
    def read(self, limit):
        return self.data[:limit]


def test_discovery_is_approved_loopback_read_only_and_bounded(monkeypatch):
    calls = []
    class Connection:
        def __init__(self, host, port, timeout):
            calls.append((host, port, timeout))
        def request(self, method, path, headers):
            calls.append((method, path, headers))
        def getresponse(self):
            return Response(json.dumps({"data": [{"id": "openclaw/default"}]}).encode())
        def close(self):
            calls.append("closed")
    monkeypatch.setattr("omnix.federation_probe.http.client.HTTPConnection", Connection)
    result = discover_local_agents(kind="openclaw", port=18789, credential="fixture", approve=lambda _: True)
    assert result == ["openclaw/default"]
    assert calls[0] == ("127.0.0.1", 18789, 5)
    assert calls[1][0:2] == ("GET", "/v1/models")
    assert calls[-1] == "closed"


def test_discovery_denies_without_approval_and_sanitises_failure(monkeypatch):
    monkeypatch.setattr("omnix.federation_probe.http.client.HTTPConnection", lambda *a, **k: pytest.fail("unexpected connection"))
    with pytest.raises(PermissionError):
        discover_local_agents(kind="hermes", port=8642, credential="fixture", approve=lambda _: False)
    with pytest.raises(ValueError):
        discover_local_agents(kind="hermes", port=8642, credential="fixture\r\nheader", approve=lambda _: True)


def test_discovery_rejects_redirect_oversize_and_malformed(monkeypatch):
    class Connection:
        response = Response(b"{}")
        def __init__(self, *args, **kwargs): pass
        def request(self, *args, **kwargs): pass
        def getresponse(self): return self.response
        def close(self): pass
    monkeypatch.setattr("omnix.federation_probe.http.client.HTTPConnection", Connection)
    for response in (Response(b"x" * 65537), Response(b'{"data":[{"id":"bad\\nname"}]}'), Response(b"{}")):
        Connection.response = response
        with pytest.raises(FederationProbeError):
            discover_local_agents(kind="hermes", port=8642, credential="fixture", approve=lambda _: True)
    response = Response(b"credential in error")
    response.status = 302
    Connection.response = response
    with pytest.raises(FederationProbeError, match="gateway discovery failed"):
        discover_local_agents(kind="openclaw", port=18789, credential="fixture", approve=lambda _: True)


def test_discovery_never_returns_a_reflected_gateway_credential(monkeypatch):
    class Connection:
        def __init__(self, *args, **kwargs): pass
        def request(self, *args, **kwargs): pass
        def getresponse(self):
            return Response(b'{"data":[{"id":"agent-fixture-secret"}]}')
        def close(self): pass
    monkeypatch.setattr("omnix.federation_probe.http.client.HTTPConnection", Connection)
    with pytest.raises(FederationProbeError, match="invalid gateway discovery response") as error:
        discover_local_agents(kind="openclaw", port=18789, credential="fixture-secret", approve=lambda _: True)
    assert "fixture-secret" not in str(error.value)


@pytest.mark.parametrize("identifier", ["agent\u202eevil", "agent\u0085other", "agent\u2028other", "agent\x1b[31m"])
def test_discovery_rejects_terminal_and_direction_controls(monkeypatch, identifier):
    class Connection:
        def __init__(self, *args, **kwargs): pass
        def request(self, *args, **kwargs): pass
        def getresponse(self): return Response(json.dumps({"data": [{"id": identifier}]}).encode())
        def close(self): pass
    monkeypatch.setattr("omnix.federation_probe.http.client.HTTPConnection", Connection)
    with pytest.raises(FederationProbeError, match="invalid gateway discovery response"):
        discover_local_agents(kind="openclaw", port=18789, credential="fixture-secret", approve=lambda _: True)
