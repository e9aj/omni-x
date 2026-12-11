import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from omnix.mcp_client import MCPConnection
from omnix.pinned_http import PinnedHTTP, PinnedTransportError
import omnix.pinned_http as pinned_http


def test_loopback_mcp_real_http_round_trip():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            data = json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": {"serverInfo": {"name": "fixture"}}}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        def log_message(self, *_args):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = MCPConnection(name="fixture", transport="http", endpoint=f"http://127.0.0.1:{server.server_port}/mcp", allowed_hosts=("127.0.0.1",))
        assert client.connect()["server"]["name"] == "fixture"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_pinned_http_head_exposes_response_headers_without_retaining_body():
    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self):
            self.send_response(200)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Set-Cookie", "session=must-not-be-retained")
            self.send_header("Content-Length", "100")
            self.end_headers()
        def log_message(self, *_args):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        header_names = []
        client = PinnedHTTP(f"http://127.0.0.1:{server.server_port}/", ("127.0.0.1",), timeout=2)
        status, body = client.request("HEAD", max_bytes=1, on_headers=lambda code, values: header_names.append((code, [name for name, _value in values])))
        assert status == 200 and body == b""
        assert "X-Content-Type-Options" in header_names[0][1]
        assert "Set-Cookie" in header_names[0][1]
        assert "must-not-be-retained" not in repr(header_names)
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=2)


def test_dns_rebinding_and_mixed_private_answers_fail_closed(monkeypatch):
    answers = ["93.184.216.34"]
    monkeypatch.setattr("omnix.pinned_http.socket.getaddrinfo", lambda *_a, **_k: [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (ip, 443)) for ip in answers])
    transport = PinnedHTTP("https://example.com/mcp", ("example.com",))
    assert transport._resolve() == ((socket.AF_INET, "93.184.216.34"),)
    answers[:] = ["93.184.216.35"]
    with pytest.raises(PermissionError, match="changed"):
        transport._resolve()
    answers[:] = ["93.184.216.34", "127.0.0.1"]
    with pytest.raises(PermissionError, match="prohibited"):
        transport._resolve()


def test_stalled_dns_times_out_and_limits_concurrent_workers(monkeypatch):
    release = threading.Event()
    entered = threading.Event()
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(pinned_http, "_resolver_slots", slots)
    def stalled(*_args, **_kwargs):
        entered.set()
        release.wait(3)
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 443))]
    monkeypatch.setattr(pinned_http.socket, "getaddrinfo", stalled)
    client = PinnedHTTP("https://example.com/mcp", ("example.com",), timeout=0.1)
    started = time.monotonic()
    try:
        with pytest.raises(PinnedTransportError, match="timed out"):
            client._resolve()
        assert entered.is_set()
        assert time.monotonic() - started < 1.0
        with pytest.raises(PinnedTransportError, match="busy"):
            client._resolve()
        # A late private answer must not become the pinned address set.
        assert client._addresses is None
    finally:
        release.set()
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        if slots.acquire(blocking=False):
            slots.release()
            break
        time.sleep(0.01)
    else:
        pytest.fail("resolver worker did not release its slot")


def test_stalled_dns_caller_cancels_without_leaking_resolver_slot(monkeypatch):
    release = threading.Event()
    entered = threading.Event()
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(pinned_http, "_resolver_slots", slots)

    def stalled(*_args, **_kwargs):
        entered.set()
        release.wait(3)
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", 443))]

    monkeypatch.setattr(pinned_http.socket, "getaddrinfo", stalled)
    client = PinnedHTTP("https://example.com/", ("example.com",), timeout=5)
    cancel = threading.Event()
    errors = []

    def resolve():
        try:
            client._resolve(cancel)
        except PinnedTransportError as exc:
            errors.append(str(exc))

    worker = threading.Thread(target=resolve, daemon=True)
    worker.start()
    try:
        assert entered.wait(2)
        cancel.set()
        worker.join(timeout=0.5)
        assert not worker.is_alive()
        assert errors == ["request cancelled"]
        assert client._addresses is None
        assert not slots.acquire(blocking=False)
    finally:
        release.set()
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        if slots.acquire(blocking=False):
            slots.release()
            break
        time.sleep(0.01)
    else:
        pytest.fail("cancelled resolver worker did not release its slot")


def test_tls_uses_pinned_address_and_original_hostname(monkeypatch):
    observed = {}
    monkeypatch.setattr("omnix.pinned_http.socket.getaddrinfo", lambda *_a, **_k: [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", 443))])
    class Socket:
        def settimeout(self, timeout): observed.setdefault("timeouts", []).append(timeout)
        def connect(self, target): observed["target"] = target
        def close(self): pass
    class Context:
        def wrap_socket(self, sock, server_hostname): observed["sni"] = server_hostname; return sock
    class Response:
        status = 200
        def read(self, _size): return b"ok"
        def read1(self, _size):
            if observed.get("body_read"):
                return b""
            observed["body_read"] = True
            return b"ok"
    class Connection:
        def __init__(self, host, port, timeout): observed["host"] = host; self.sock = None
        def request(self, method, path, body, headers): observed["path"] = path
        def getresponse(self): return Response()
        def close(self): pass
    monkeypatch.setattr("omnix.pinned_http.socket.socket", lambda *_: Socket())
    monkeypatch.setattr("omnix.pinned_http.ssl.create_default_context", lambda: Context())
    monkeypatch.setattr("omnix.pinned_http.http.client.HTTPConnection", Connection)
    assert PinnedHTTP("https://example.com/mcp", ("example.com",), timeout=7).request("POST", b"{}") == (200, b"ok")
    assert observed["timeouts"] == [7, 0.1]
    assert observed["target"] == ("93.184.216.34", 443)
    assert observed["sni"] == observed["host"] == "example.com"


def test_transport_rejects_insecure_or_privileged_endpoints():
    for endpoint in ("http://example.com/", "https://127.0.0.1@evil.test/", "https://10.0.0.1/", "https://example.com/?token=x"):
        with pytest.raises((PermissionError, ValueError)):
            PinnedHTTP(endpoint, ("example.com", "evil.test", "10.0.0.1"))


def test_transport_rejects_spoofed_authority_headers_before_dns(monkeypatch):
    monkeypatch.setattr("omnix.pinned_http.socket.getaddrinfo", lambda *_a, **_k: pytest.fail("DNS queried"))
    client = PinnedHTTP("https://example.com/", ("example.com",))
    for headers in ({"Host": "other.test"}, {"Host ": "other.test"}, {"X-Test": "value\r\nHost: other.test"}):
        with pytest.raises(ValueError, match="headers"):
            client.request("GET", headers=headers)


def test_slow_response_cannot_extend_request_indefinitely():
    class SlowHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            try:
                for _ in range(100):
                    self.wfile.write(b"x")
                    self.wfile.flush()
                    time.sleep(0.04)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
        def log_message(self, *_args):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), SlowHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = PinnedHTTP(f"http://127.0.0.1:{server.server_port}/", ("127.0.0.1",), timeout=0.25)
        started = time.monotonic()
        with pytest.raises(PinnedTransportError):
            client.request("GET")
        assert time.monotonic() - started < 1.5
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_request_cancel_closes_in_flight_socket():
    response_started = threading.Event()

    class WaitingHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"x")
            self.wfile.flush()
            response_started.set()
            try:
                time.sleep(3)
                self.wfile.write(b"y" * 99)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), WaitingHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    cancel = threading.Event()
    outcomes = []

    def request():
        try:
            PinnedHTTP(f"http://127.0.0.1:{server.server_port}/", ("127.0.0.1",), timeout=5).request("GET", cancel_event=cancel)
        except PinnedTransportError as exc:
            outcomes.append(str(exc))

    worker = threading.Thread(target=request, daemon=True)
    worker.start()
    try:
        assert response_started.wait(2)
        started = time.monotonic()
        cancel.set()
        worker.join(timeout=1)
        assert not worker.is_alive()
        assert outcomes == ["request cancelled"]
        assert time.monotonic() - started < 1
    finally:
        cancel.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
