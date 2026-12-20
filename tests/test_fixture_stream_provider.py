"""Bounded evidence exposed by the local-only packaged provider fixture."""
from __future__ import annotations

import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

from scripts.fixture_stream_provider import Handler
from omnix.config import Settings
from omnix.discovery import current_free_model
from omnix.providers import ModelClient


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


def test_fixture_supports_verified_free_catalogue_and_incremental_stream(monkeypatch):
    monkeypatch.setattr("omnix.discovery.get_secret", lambda *_: None)
    monkeypatch.setattr("omnix.providers.get_secret", lambda *_: None)
    monkeypatch.delenv("OMNIROUTE_API_KEY", raising=False)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    server.mode = "gate-first"
    server.accepted, server.released, server.waiting = (threading.Event() for _ in range(3))
    server.request_lock = threading.Lock()
    server.request_count, server.request_models = 0, []
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    serving.start()
    settings = Settings(provider="omniroute", model="fixture-free", mode="FREE", allow_paid=False,
                        base_url=f"http://127.0.0.1:{server.server_port}/v1", free_models=["fixture-free"])
    schema = [{"type": "function", "function": {"name": "fixture_echo", "parameters": {"type": "object"}}}]
    first = threading.Event()
    chunks, results, errors = [], [], []

    def stream():
        try:
            def delta(text):
                chunks.append(text)
                if text == "fixture ":
                    first.set()
            results.append(ModelClient(settings).stream([{"role": "user", "content": "fixture prompt"}], schema, on_delta=delta))
        except Exception as error:
            errors.append(error)

    worker = threading.Thread(target=stream, daemon=True)
    try:
        assert current_free_model(settings, "fixture-free")["capabilities"]["tool_calling"] is True
        assert current_free_model(settings, "fixture-free-alt")["free"] is True
        worker.start()
        assert first.wait(10), errors
        assert not results
        server.released.set()
        worker.join(10)
        assert not worker.is_alive() and not errors
        assert "".join(chunks) == "fixture response"
        assert results[0]["choices"][0]["message"]["content"] == "fixture response"
        result = ModelClient(settings).complete([{"role": "user", "content": "__omnix_fixture_tool_call__"}], schema)
        assert result["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "fixture_echo"
    finally:
        server.released.set()
        if worker.ident is not None:
            worker.join(10)
        server.shutdown()
        server.server_close()
        serving.join(5)
