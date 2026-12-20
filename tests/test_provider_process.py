"""Hosted loopback tests for cancellable provider process isolation."""
from __future__ import annotations

import os
import io
import json
import queue
import select
import signal
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from omnix.config import Settings
from omnix.provider_process import _worker_environment, execute_provider
from omnix.provider_worker import _watch_parent, worker_main
from omnix.providers import ProviderError
from omnix.process_isolation import ProcessIsolationError
from omnix.python_process import python_command


class _FakeOwnedProcessJob:
    """Only for fake Popen objects without a native Windows process handle."""

    def __init__(self, *_args, **_kwargs):
        pass

    def close(self):
        pass

    def resume(self):
        pass


requires_process = pytest.mark.skipif(
    os.environ.get("OMNIX_RUN_PROVIDER_PROCESS_TESTS") != "1",
    reason="requires authorised subprocess and loopback fixture execution",
)


def test_worker_environment_excludes_unrelated_values(monkeypatch):
    monkeypatch.setenv("OMNIX_UNRELATED_FIXTURE", "not-sensitive")
    monkeypatch.setenv("OMNIX_MASTER_KEY", "synthetic-fixture")
    monkeypatch.setenv("NVIDIA_API_KEY", "synthetic-fixture")
    monkeypatch.setenv("OMNIX_DATA_DIR", "synthetic-private-runtime-directory")
    environment = _worker_environment(Settings(provider="omniroute"))
    assert "OMNIX_UNRELATED_FIXTURE" not in environment
    assert "OMNIX_IPC_TOKEN" not in {key.upper() for key in environment}
    assert "NVIDIA_API_KEY" not in environment
    assert "OMNIX_MASTER_KEY" not in environment
    assert "OMNIX_DATA_DIR" not in environment
    assert _worker_environment(Settings(provider="chatgpt"))["OMNIX_DATA_DIR"] == "synthetic-private-runtime-directory"
    assert ("OMNIX_MASTER_KEY" in _worker_environment(Settings(provider="chatgpt"))) is (os.name != "nt")


def test_frozen_worker_excludes_python_startup_overrides(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("PYTHONPATH", "synthetic-import-path")
    monkeypatch.setenv("PYTHONHOME", "synthetic-python-home")
    monkeypatch.setenv("VIRTUAL_ENV", "synthetic-virtual-env")
    monkeypatch.setenv("_PYI_APPLICATION_HOME_DIR", "synthetic-pyinstaller-home")
    environment = _worker_environment(Settings(provider="omniroute"))
    assert all(key not in {name.upper() for name in environment} for key in
               ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"))
    assert environment["_PYI_APPLICATION_HOME_DIR"] == "synthetic-pyinstaller-home"


def test_worker_rejects_invalid_parent_without_starting_watch():
    with pytest.raises(ProviderError, match="parent is unavailable"):
        _watch_parent(0, None)


@pytest.mark.skipif(os.name != "nt", reason="Windows process identity")
def test_windows_process_identity_matches_owned_handle():
    import ctypes
    from ctypes import wintypes
    from omnix.process_identity import current_windows_creation_time, windows_creation_time
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, os.getpid())
    assert handle
    try:
        assert windows_creation_time(handle) == current_windows_creation_time()
    finally:
        kernel.CloseHandle(handle)


def test_worker_protocol_emits_stream_and_result_without_external_access(monkeypatch):
    request = {"parent_pid": 123, "settings": asdict(Settings(provider="omniroute")), "messages": [], "tools": [], "stream": True, "credential": None}
    stdin = type("Input", (), {"buffer": io.BytesIO(json.dumps(request).encode() + b"\n")})()
    stdout = io.StringIO()
    class FakeClient:
        def __init__(self, _settings, **_kwargs):
            pass
        def stream(self, _messages, _tools, _parameters, on_delta):
            on_delta("partial")
            return {"choices": [{"message": {"content": "complete"}}]}
    monkeypatch.setattr("omnix.provider_worker.ModelClient", FakeClient)
    observed_parents = []
    monkeypatch.setattr("omnix.provider_worker._watch_parent", lambda pid, created: observed_parents.append((pid, created)))
    monkeypatch.setattr("sys.stdin", stdin)
    monkeypatch.setattr("sys.stdout", stdout)
    assert worker_main() == 0
    assert observed_parents == [(123, None)]
    events = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert events[0] == {"type": "delta", "text": "partial"}
    assert events[1]["result"]["choices"][0]["message"]["content"] == "complete"


def test_worker_protocol_preserves_chatgpt_account_pin(monkeypatch):
    request = {"parent_pid": 123, "settings": asdict(Settings(provider="chatgpt", model="fixture", mode="SMART")),
               "messages": [], "tools": [], "stream": False, "plan_account_id": "oaiapp_fixture", "plan_usage_authorized": True, "credential": None}
    stdin = type("Input", (), {"buffer": io.BytesIO(json.dumps(request).encode() + b"\n")})()
    stdout = io.StringIO()
    observed = []

    class FakeClient:
        def __init__(self, _settings, *, plan_account_id=None, plan_usage_authorized=False, credential_override=None):
            observed.append(plan_account_id)
            assert plan_usage_authorized is True
            assert credential_override is None
        def complete(self, *_args):
            return {"choices": [{"message": {"content": "fixture"}}]}

    monkeypatch.setattr("omnix.provider_worker.ModelClient", FakeClient)
    monkeypatch.setattr("omnix.provider_worker._watch_parent", lambda *_args: None)
    monkeypatch.setattr("sys.stdin", stdin)
    monkeypatch.setattr("sys.stdout", stdout)
    assert worker_main() == 0
    assert observed == ["oaiapp_fixture"]


@pytest.mark.parametrize("mode,authorized", [("SMART", False), ("SMART", 1), ("FREE", True)])
def test_chatgpt_plan_without_request_authorisation_never_starts_worker(monkeypatch, mode, authorized):
    monkeypatch.setattr("omnix.provider_process.subprocess.Popen", lambda *_a, **_k: pytest.fail("worker started"))
    with pytest.raises(ProviderError, match="request-level financial authorisation"):
        execute_provider(Settings(provider="chatgpt", mode=mode, allow_paid=True), [], None, None,
                         None, threading.Event(), plan_usage_authorized=authorized)


def test_worker_protocol_rejects_invalid_input_without_echoing_it(monkeypatch):
    stdin = type("Input", (), {"buffer": io.BytesIO(b"not-json-fixture\n")})()
    stdout = io.StringIO()
    monkeypatch.setattr("sys.stdin", stdin)
    monkeypatch.setattr("sys.stdout", stdout)
    assert worker_main() == 1
    assert json.loads(stdout.getvalue()) == {"type": "error", "error": "Provider worker failed"}


def test_worker_protocol_rejects_missing_scoped_credential(monkeypatch):
    request = {"parent_pid": 123, "settings": asdict(Settings(provider="nvidia")),
               "messages": [], "tools": [], "stream": False}
    stdin = type("Input", (), {"buffer": io.BytesIO(json.dumps(request).encode() + b"\n")})()
    stdout = io.StringIO()
    monkeypatch.setattr("omnix.provider_worker._watch_parent", lambda *_args: None)
    monkeypatch.setattr("omnix.provider_worker.ModelClient", lambda *_args, **_kwargs: pytest.fail("unscoped worker started"))
    monkeypatch.setattr("sys.stdin", stdin)
    monkeypatch.setattr("sys.stdout", stdout)
    assert worker_main() == 1
    assert json.loads(stdout.getvalue()) == {"type": "error", "error": "Provider request is invalid"}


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
    monkeypatch.setattr("omnix.provider_process.OwnedProcessJob", _FakeOwnedProcessJob)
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
    monkeypatch.setattr("omnix.provider_process.OwnedProcessJob", _FakeOwnedProcessJob)
    execute_provider(ExtendedSettings(provider="omniroute"), [], None, None, None, threading.Event())
    assert "custom_note" not in json.loads(processes[0].stdin.sent)["settings"]


def test_parent_pipes_only_selected_credential_after_job_attachment(monkeypatch):
    observed = {}
    class CapturePipe(io.BytesIO):
        def write(self, data):
            if os.name == "nt":
                assert observed.get("job_attached") is True
                assert observed.get("resumed") is True
            return super().write(data)
        def close(self):
            self.sent = self.getvalue()
            super().close()

    class FakeProcess:
        def __init__(self, command, **kwargs):
            observed["command"] = command
            observed["environment"] = kwargs["env"]
            self.stdin = CapturePipe()
            self.stdout = io.BytesIO(b'{"type":"result","result":{}}\n')
            self.pid = 123
            observed["process"] = self
        def poll(self):
            return 0
        def wait(self, timeout=None):
            return 0

    class TrackedJob:
        def __init__(self, *_args, **_kwargs):
            observed["job_attached"] = True
        def close(self):
            pass
        def resume(self):
            observed["resumed"] = True

    monkeypatch.setenv("NVIDIA_API_KEY", "selected-fixture-value")
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated-fixture-value")
    monkeypatch.setattr("omnix.provider_process.get_secret", lambda _name: None)
    monkeypatch.setattr("omnix.provider_process.subprocess.Popen", FakeProcess)
    monkeypatch.setattr("omnix.provider_process.OwnedProcessJob", TrackedJob)
    execute_provider(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b"),
                     [], None, None, None, threading.Event())
    payload = json.loads(observed["process"].stdin.sent)
    if os.name == "nt":
        assert observed["job_attached"]
        assert observed["resumed"]
    assert payload["credential"] == "selected-fixture-value"
    assert "NVIDIA_API_KEY" not in observed["environment"]
    assert "OPENAI_API_KEY" not in observed["environment"]
    assert "selected-fixture-value" not in " ".join(observed["command"])


@pytest.mark.skipif(os.name != "nt", reason="Windows suspended worker only")
def test_failed_suspended_worker_resume_never_sends_payload(monkeypatch):
    observed = {}
    class FakeProcess:
        def __init__(self, _command, **kwargs):
            observed["flags"] = kwargs["creationflags"]
            self.stdin, self.stdout, self.pid = io.BytesIO(), io.BytesIO(), 123
            observed["process"] = self
        def poll(self):
            return 0
        def wait(self, timeout=None):
            return 0
    class FailedJob:
        def __init__(self, *_args, **_kwargs):
            pass
        def resume(self):
            raise ProcessIsolationError("synthetic resume failure")
        def close(self):
            observed["job_closed"] = True
    monkeypatch.setattr("omnix.provider_process.subprocess.Popen", FakeProcess)
    monkeypatch.setattr("omnix.provider_process.OwnedProcessJob", FailedJob)
    with pytest.raises(ProviderError, match="containment unavailable"):
        execute_provider(Settings(provider="omniroute"), [], None, None, None, threading.Event())
    assert observed["flags"] & 0x00000004
    assert observed["job_closed"]
    assert observed["process"].stdin.getvalue() == b""


def test_provider_worker_request_carries_only_the_pinned_chatgpt_account(monkeypatch):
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
    monkeypatch.setattr("omnix.provider_process.OwnedProcessJob", _FakeOwnedProcessJob)
    execute_provider(Settings(provider="chatgpt", model="fixture", mode="SMART"), [], None, None,
                     None, threading.Event(), plan_account_id="oaiapp_fixture", plan_usage_authorized=True)
    assert json.loads(processes[0].stdin.sent)["plan_account_id"] == "oaiapp_fixture"
    with pytest.raises(ProviderError, match="account selection is invalid"):
        execute_provider(Settings(provider="omniroute"), [], None, None, None, threading.Event(),
                         plan_account_id="oaiapp_fixture")


def test_already_cancelled_request_never_starts_worker(monkeypatch):
    cancel = threading.Event()
    cancel.set()
    monkeypatch.setattr("omnix.provider_process.subprocess.Popen", lambda *_args, **_kwargs: pytest.fail("worker started"))
    with pytest.raises(RuntimeError, match="Task cancelled"):
        execute_provider(Settings(provider="omniroute"), [], None, None, None, cancel)


def test_expired_task_deadline_never_starts_worker(monkeypatch):
    monkeypatch.setattr("omnix.provider_process.subprocess.Popen", lambda *_args, **_kwargs: pytest.fail("worker started"))
    with pytest.raises(RuntimeError, match="Task timeout exceeded"):
        execute_provider(Settings(provider="omniroute"), [], None, None, None, threading.Event(), deadline=time.monotonic() - 1)


@requires_process
@pytest.mark.parametrize(("after_partial", "streaming", "expire"), [(False, True, False), (False, False, False), (True, True, False), (False, True, True)])
def test_cancel_terminates_provider_waiting_on_loopback(after_partial, streaming, expire, tmp_path, monkeypatch):
    accepted, release, partial = threading.Event(), threading.Event(), threading.Event()

    class ProviderHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'{"data":[{"id":"local-free","free":true}]}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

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
    deadline = time.monotonic() + 8 if expire else None

    def run():
        try:
            execute_provider(settings, [{"role": "user", "content": "fixture"}], None, None,
                             (lambda _text: partial.set()) if streaming else None, cancel, deadline=deadline)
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
        if not expire:
            cancel.set()
        thread.join(12)
        assert not thread.is_alive()
        assert result == ["Task timeout exceeded" if expire else "Task cancelled"]
        assert time.monotonic() - started < (12 if expire else 10)
    finally:
        release.set()
        thread.join(10)
        server.shutdown()
        server.server_close()
        server_thread.join(5)


@requires_process
def test_worker_exits_when_owning_runtime_dies(tmp_path, monkeypatch):
    if os.name != "nt" and not (hasattr(os, "pidfd_open") and hasattr(signal, "pidfd_send_signal")):
        pytest.skip("safe process-handle cleanup is unavailable")
    accepted, disconnected = threading.Event(), threading.Event()

    class ProviderHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'{"data":[{"id":"local-free","free":true}]}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n')
            self.wfile.flush()
            accepted.set()
            self.connection.settimeout(15)
            try:
                while self.connection.recv(1024):
                    pass
                disconnected.set()
            except (ConnectionResetError, BrokenPipeError):
                disconnected.set()
            except OSError:
                pass

        def log_message(self, *_args):
            pass

    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    server = ThreadingHTTPServer(("127.0.0.1", 0), ProviderHandler)
    server.daemon_threads = True
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    code = """
import json, sys, threading
import omnix.provider_process as boundary
from omnix.config import Settings
original = boundary.subprocess.Popen
def capture(*args, **kwargs):
    child = original(*args, **kwargs)
    print(child.pid, flush=True)
    return child
boundary.subprocess.Popen = capture
settings = Settings(**json.loads(sys.stdin.readline()))
boundary.execute_provider(settings, [], None, None, lambda text: print('partial', flush=True), threading.Event())
"""
    command, environment = python_command(["-c", code])
    wrapper = subprocess.Popen(command, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                               start_new_session=(os.name != "nt"))
    lines: queue.Queue[str] = queue.Queue()
    def read_lines():
        for line in wrapper.stdout:
            lines.put(line.strip())
    reader = threading.Thread(target=read_lines, daemon=True)
    reader.start()
    handle = None
    try:
        settings = Settings(provider="omniroute", model="local-free", mode="FREE", free_models=["local-free"],
                            base_url=f"http://127.0.0.1:{server.server_port}/v1")
        wrapper.stdin.write(json.dumps(asdict(settings)) + "\n")
        wrapper.stdin.close()
        worker_pid = int(lines.get(timeout=15))
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel.OpenProcess.restype = wintypes.HANDLE
            kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            kernel.WaitForSingleObject.restype = wintypes.DWORD
            kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            handle = kernel.OpenProcess(0x00100001, False, worker_pid)  # SYNCHRONIZE | PROCESS_TERMINATE
            assert handle
        else:
            handle = os.pidfd_open(worker_pid)
        assert accepted.wait(15)
        assert lines.get(timeout=10) == "partial"
        wrapper.kill()
        wrapper.wait(timeout=10)
        assert disconnected.wait(10)
        if os.name == "nt":
            assert kernel.WaitForSingleObject(handle, 10000) == 0
        else:
            assert select.select([handle], [], [], 10)[0]
    finally:
        if wrapper.poll() is None:
            wrapper.kill()
            wrapper.wait(timeout=10)
        if handle is not None:
            if os.name == "nt":
                if kernel.WaitForSingleObject(handle, 0) == 0x102:
                    kernel.TerminateProcess(handle, 1)
                kernel.CloseHandle(handle)
            else:
                if not select.select([handle], [], [], 0)[0]:
                    signal.pidfd_send_signal(handle, signal.SIGKILL)
                os.close(handle)
        server.shutdown()
        server.server_close()
        server_thread.join(5)
        reader.join(2)
