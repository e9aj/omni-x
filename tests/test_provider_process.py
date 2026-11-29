"""Hosted loopback tests for cancellable provider process isolation."""
from __future__ import annotations

import os
import io
import json
import threading
import time
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from omnix.config import Settings
from omnix.provider_process import _worker_environment, execute_provider
from omnix.provider_worker import worker_main


requires_process = pytest.mark.skipif(
    os.environ.get("OMNIX_RUN_PROVIDER_PROCESS_TESTS") != "1",
    reason="requires authorised subprocess and loopback fixture execution",
)


def test_worker_environment_excludes_unrelated_values(monkeypatch):
    monkeypatch.setenv("OMNIX_UNRELATED_FIXTURE", "not-sensitive")
    environment = _worker_environment(Settings(provider="omniroute"))
    assert "OMNIX_UNRELATED_FIXTURE" not in environment
    assert "OMNIX_IPC_TOKEN" not in {key.upper() for key in environment}


def test_worker_protocol_emits_stream_and_result_without_external_access(monkeypatch):
    request = {"settings": asdict(Settings(provider="omniroute")), "messages": [], "tools": [], "stream": True}
    stdin = type("Input", (), {"buffer": io.BytesIO(json.dumps(request).encode() + b"\n")})()
    stdout = io.StringIO()
    class FakeClient:
        def __init__(self, _settings):
            pass
        def stream(self, _messages, _tools, _parameters, on_delta):
            on_delta("partial")
            return {"choices": [{"message": {"content": "complete"}}]}
    monkeypatch.setattr("omnix.provider_worker.ModelClient", FakeClient)
    monkeypatch.setattr("sys.stdin", stdin)
    monkeypatch.setattr("sys.stdout", stdout)
    assert worker_main() == 0
    events = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert events[0] == {"type": "delta", "text": "partial"}
    assert events[1]["result"]["choices"][0]["message"]["content"] == "complete"


def test_worker_protocol_rejects_invalid_input_without_echoing_it(monkeypatch):
    stdin = type("Input", (), {"buffer": io.BytesIO(b"not-json-fixture\n")})()
    stdout = io.StringIO()
    monkeypatch.setattr("sys.stdin", stdin)
    monkeypatch.setattr("sys.stdout", stdout)
    assert worker_main() == 1
    assert json.loads(stdout.getvalue()) == {"type": "error", "error": "Provider worker failed"}


def test_parent_consumes_worker_events_without_command_line_content(monkeypatch):
    wire = (b'{"type":"delta","text":"partial"}\n'
            b'{"type":"result","result":{"choices":[{"message":{"content":"complete"}}]}}\n')
    launched = []
    class FakeProcess:
        def __init__(self, command, **_kwargs):
            launched.append(command)
            self.stdin, self.stdout, self.pid = io.BytesIO(), io.BytesIO(wire), 123
        def poll(self):
            return 0
        def wait(self, timeout=None):
            return 0
    monkeypatch.setattr("omnix.provider_process.subprocess.Popen", FakeProcess)
    chunks = []
    result = execute_provider(Settings(provider="omniroute"), [{"role": "user", "content": "fixture prompt"}],
                              None, None, chunks.append, threading.Event())
    assert chunks == ["partial"]
    assert result["choices"][0]["message"]["content"] == "complete"
    assert "fixture prompt" not in " ".join(launched[0])


def test_worker_request_uses_only_core_settings(monkeypatch):
    @dataclass
    class ExtendedSettings(Settings):
        custom_note: str = "local-only"
    class CapturePipe(io.BytesIO):
        def close(self):
            self.sent = self.getvalue()
            super().close()
    processes = []
    class FakeProcess:
        def __init__(self, _command, **_kwargs):
            self.stdin = CapturePipe()
            self.stdout = io.BytesIO(b'{"type":"result","result":{}}\n')
            self.pid = 123
            processes.append(self)
        def poll(self):
            return 0
        def wait(self, timeout=None):
            return 0
    monkeypatch.setattr("omnix.provider_process.subprocess.Popen", FakeProcess)
    execute_provider(ExtendedSettings(provider="omniroute"), [], None, None, None, threading.Event())
    assert "custom_note" not in json.loads(processes[0].stdin.sent)["settings"]


def test_already_cancelled_request_never_starts_worker(monkeypatch):
    cancel = threading.Event()
    cancel.set()
    monkeypatch.setattr("omnix.provider_process.subprocess.Popen", lambda *_args, **_kwargs: pytest.fail("worker started"))
    with pytest.raises(RuntimeError, match="Task cancelled"):
        execute_provider(Settings(provider="omniroute"), [], None, None, None, cancel)


@requires_process
@pytest.mark.parametrize(("after_partial", "streaming"), [(False, True), (False, False), (True, True)])
def test_cancel_terminates_provider_waiting_on_loopback(after_partial, streaming, tmp_path, monkeypatch):
    accepted, release, partial = threading.Event(), threading.Event(), threading.Event()

    class ProviderHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            accepted.set()
            if after_partial:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n')
                self.wfile.flush()
            release.wait(15)

        def log_message(self, *_args):
            pass

    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    server = ThreadingHTTPServer(("127.0.0.1", 0), ProviderHandler)
    server.daemon_threads = True
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    cancel = threading.Event()
    result: list[str] = []
    settings = Settings(provider="omniroute", model="local-free", mode="FREE", free_models=["local-free"],
                        base_url=f"http://127.0.0.1:{server.server_port}/v1")

    def run():
        try:
            execute_provider(settings, [{"role": "user", "content": "fixture"}], None, None,
                             (lambda _text: partial.set()) if streaming else None, cancel)
            result.append("unexpected completion")
        except Exception as exc:
            result.append(str(exc))

    thread = threading.Thread(target=run)
    thread.start()
    try:
        assert accepted.wait(15)
        if after_partial:
            assert partial.wait(10)
        started = time.monotonic()
        cancel.set()
        thread.join(10)
        assert not thread.is_alive()
        assert result == ["Task cancelled"]
        assert time.monotonic() - started < 10
    finally:
        release.set()
        thread.join(10)
        server.shutdown()
        server.server_close()
        server_thread.join(5)
