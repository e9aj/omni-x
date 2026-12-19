"""Bounded evidence exposed by the local-only packaged provider fixture."""
from __future__ import annotations

import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

from scripts.fixture_stream_provider import Handler


def test_fixture_status_counts_requests_without_exposing_prompt():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    server.mode = "normal"
    server.accepted = threading.Event()
    server.released = threading.Event()
    server.waiting = threading.Event()
    server.request_lock = threading.Lock()
    server.request_count = 0
    server.request_models = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urllib.request.urlopen(base + "/status", timeout=3) as response:
            before = json.loads(response.read())
        assert before["accepted"] is False and before["request_count"] == 0
        for model in ("fixture-free", "fixture-free-alt"):
            body = json.dumps({"model": model, "messages": [{"role": "user", "content": "private synthetic prompt"}], "stream": False}).encode()
            request = urllib.request.Request(base + "/v1/chat/completions", data=body,
                                             headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(request, timeout=3) as response:
                assert response.status == 200
        with urllib.request.urlopen(base + "/status", timeout=3) as response:
            after = json.loads(response.read())
        assert after["accepted"] is True and after["request_count"] == 2
        assert after["request_models"] == ["fixture-free", "fixture-free-alt"]
        assert "private synthetic prompt" not in json.dumps(after)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
