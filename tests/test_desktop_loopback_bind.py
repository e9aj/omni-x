"""Desktop loopback startup must not depend on reverse name resolution."""
import http.client
import socket
import threading
from http.server import ThreadingHTTPServer

from omnix.desktop_server import DesktopServer, Handler


def test_literal_loopback_health_never_resolves_names(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-test-token")

    def forbidden(*_args, **_kwargs):
        raise AssertionError("loopback startup must not resolve names")

    monkeypatch.setattr(socket, "getfqdn", forbidden)
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    try:
        assert server.server_name == "127.0.0.1"
        assert server.server_address == ("127.0.0.1", server.server_port)
        for headers, expected in (({}, 401), ({"Authorization": "Bearer synthetic-test-token",
                                               "Origin": "tauri://localhost"}, 200),
                                  ({"Authorization": "Bearer synthetic-test-token", "Origin": "tauri://localhost",
                                    "Host": "untrusted.invalid"}, 403)):
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
            try:
                connection.request("GET", "/v1/health", headers=headers)
                response = connection.getresponse()
                assert response.status == expected
                response.read()
            finally:
                connection.close()
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()
    assert not thread.is_alive()


def test_other_addresses_keep_standard_bind_behaviour(monkeypatch):
    server = DesktopServer.__new__(DesktopServer)
    server.server_address = ("localhost", 0)
    calls = []
    monkeypatch.setattr(ThreadingHTTPServer, "server_bind", lambda self: calls.append(self))
    server.server_bind()
    assert calls == [server]
