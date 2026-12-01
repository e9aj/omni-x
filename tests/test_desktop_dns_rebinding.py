"""Regression for Paperclip GHSA-x8hx-rhr2-9rf7's loopback rebinding pattern."""
import http.client
import threading
from contextlib import contextmanager
from http.server import ThreadingHTTPServer

from omnix.desktop_server import Handler


@contextmanager
def server_running():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def request(port, method, path, hosts, *, origin="tauri://localhost", token="fixture-token"):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.putrequest(method, path, skip_host=True)
        for host in hosts:
            connection.putheader("Host", host)
        connection.putheader("Origin", origin)
        connection.putheader("Authorization", "Bearer " + token)
        # The requests exercise host/auth rejection (or GET health) only. Do
        # not send an unread body: closing a socket with unread bytes can
        # abort the connection on Windows before the client reads the reply.
        connection.putheader("Content-Length", "0")
        connection.endheaders()
        response = connection.getresponse()
        response.read()
        return response.status
    finally:
        connection.close()


def test_rebinding_hosts_are_rejected_before_get_and_mutation(monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "fixture-token")
    with server_running() as port:
        assert request(port, "GET", "/v1/health", [f"127.0.0.1:{port}"]) == 200
        assert request(port, "GET", "/v1/health", ["127.0.0.1"]) == 200
        assert request(port, "GET", "/v1/health", [f"localhost:{port}"]) == 200
        assert request(port, "GET", "/v1/health", [f"[::1]:{port}"]) == 200
        for host in (f"attacker.example:{port}", f"127.0.0.1.attacker.example:{port}", f"127.0.0.1:{port + 1}"):
            assert request(port, "GET", "/v1/health", [host]) == 403
            assert request(port, "POST", "/v1/settings", [host]) == 403
        assert request(port, "GET", "/v1/health", []) == 403
        assert request(port, "GET", "/v1/health", [f"127.0.0.1:{port}", f"attacker.example:{port}"]) == 403
        assert request(port, "GET", "/v1/health", [f"127.0.0.1:{port}, attacker.example"]) == 403
        assert request(port, "OPTIONS", "/v1/settings", [f"attacker.example:{port}"]) == 501
        assert request(port, "GET", "/v1/health", [f"127.0.0.1:{port}"], origin="http://attacker.example") == 401
        assert request(port, "GET", "/v1/health", [f"127.0.0.1:{port}"], token="wrong") == 401
