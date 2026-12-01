"""Bounded body handling on unauthenticated loopback requests."""
import http.client
import socket
import threading
import time
from email.message import Message
from http.server import ThreadingHTTPServer

import pytest

from omnix.desktop_server import Handler


def test_rejected_post_with_small_body_receives_401(monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "fixture-token")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for _ in range(10):
            conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
            try:
                conn.request("POST", "/v1/workflows/preview", body=b'{}')
                response = conn.getresponse()
                assert response.status == 401
                response.read()
            finally:
                conn.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_stalled_unauthenticated_body_does_not_delay_rejection(monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "fixture-token")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with socket.create_connection(("127.0.0.1", server.server_port), timeout=2) as client:
            client.settimeout(2)
            start = time.monotonic()
            client.sendall(f"POST /v1/workflows/preview HTTP/1.1\r\nHost: 127.0.0.1:{server.server_port}\r\nContent-Length: 16000\r\n\r\n".encode())
            assert b" 401 " in client.recv(1024)
            assert time.monotonic() - start < 1
            # The handler must close despite the client never supplying data.
            while client.recv(1024):
                pass
            assert time.monotonic() - start < 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("lengths, transfer", [
    (["16385"], None), (["1", "1"], None), (["1"], "chunked"), (["-1"], None),
])
def test_untrusted_ambiguous_or_oversized_bodies_are_not_drained(lengths, transfer):
    handler = Handler.__new__(Handler)
    handler.headers = Message()
    for length in lengths:
        handler.headers.add_header("Content-Length", length)
    if transfer:
        handler.headers.add_header("Transfer-Encoding", transfer)
    handler._json = lambda status, payload: None
    # No socket or reader is installed: touching either fails the test.
    handler._reject(401, "denied")
    assert handler.close_connection
