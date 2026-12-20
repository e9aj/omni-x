"""Synthetic tests of the gated LPAC handshake and owned pipe cancellation."""
import json
import os
from pathlib import Path
import subprocess
import threading
import time

import pytest

from omnix.python_process import python_command

from omnix import lpac_provider_broker as broker
from omnix.bounded_worker_pipes import exchange_owned_pipes
from omnix.config import Settings


def call(monkeypatch, handshake, transport, *, cancel=None, deadline=None, admit=lambda _: True):
    monkeypatch.setattr(broker, "_BROKERED_LPAC_PROVIDER_ENABLED", True)
    monkeypatch.setattr(broker, "_owned_lpac_handshake", handshake)
    from omnix import provider_process
    monkeypatch.setattr(provider_process, "execute_provider", transport)
    return broker.execute_brokered_lpac_provider(
        Settings(provider="omniroute", model="synthetic"), [{"role": "user", "content": "private fixture"}],
        None, None, None, cancel if cancel is not None else threading.Event(),
        deadline=deadline if deadline is not None else time.monotonic() + 5,
        plan_account_id=None, admit=admit)


def test_owned_handshake_only_receives_id_and_returns_trusted_result(monkeypatch):
    ids, calls = [], []
    def handshake(request_id, cancel, deadline):
        ids.append(request_id)
        assert len(request_id) == 43 and "private" not in request_id
        return json.dumps({"type": "provider_request", "request_id": request_id}).encode() + b"\n"
    def transport(settings, messages, *_args, **_kwargs):
        calls.append((settings.model, messages))
        return {"trusted": True}
    assert call(monkeypatch, handshake, transport) == {"trusted": True}
    assert len(ids) == len(calls) == 1
    assert calls[0][1][0]["content"] == "private fixture"


@pytest.mark.parametrize("frame", [b'{}\n', b'{"type":"result","result":{"trusted":false}}\n',
                                   b'{"type":"provider_request","request_id":"wrong"}\n'])
def test_forged_worker_output_never_reaches_transport(monkeypatch, frame):
    with pytest.raises(broker.ProviderBrokerError):
        call(monkeypatch, lambda *_: frame, lambda *_a, **_k: pytest.fail("transport called"))


def test_cancel_and_expiry_before_and_after_handshake(monkeypatch):
    event = threading.Event()
    event.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        call(monkeypatch, lambda *_: pytest.fail("handshake called"), lambda *_a, **_k: None, cancel=event)
    with pytest.raises(RuntimeError, match="timeout"):
        call(monkeypatch, lambda *_: pytest.fail("handshake called"), lambda *_a, **_k: None,
             deadline=time.monotonic() - 1)
    event.clear()
    def interrupted(request_id, *_):
        event.set()
        return json.dumps({"type": "provider_request", "request_id": request_id}).encode() + b"\n"
    with pytest.raises(broker.ProviderBrokerError, match="cancelled"):
        call(monkeypatch, interrupted, lambda *_a, **_k: pytest.fail("transport called"), cancel=event)


@pytest.mark.parametrize("expired", [False, True])
def test_owned_pipes_close_without_writing_when_stopped(expired):
    class Worker:
        closed = False
        def close(self):
            self.closed = True
        def wait(self, _ms):
            pytest.fail("wait called")
    worker = Worker()
    input_read, input_write = os.pipe()
    output_read, output_write = os.pipe()
    error_read, error_write = os.pipe()
    event = threading.Event()
    if not expired:
        event.set()
    try:
        with pytest.raises(TimeoutError if expired else RuntimeError):
            exchange_owned_pipes(worker, b"opaque\n", input_write, output_read, error_read,
                                 cancel_event=event, deadline=time.monotonic() - 1 if expired else time.monotonic() + 5)
        assert worker.closed
        assert os.read(input_read, 8) == b""
    finally:
        for fd in (input_read, output_write, error_write):
            os.close(fd)


@pytest.mark.skipif(os.name != "nt", reason="Windows parent handle")
def test_real_handshake_worker_accepts_only_parent_bound_opaque_request():
    from omnix.process_identity import current_windows_creation_time, duplicate_parent_watch_handle
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    command, env = python_command(["-c", "from omnix.lpac_provider_worker import broker_worker_main; raise SystemExit(broker_worker_main())"], env)
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, env=env) as child:
        try:
            handle = duplicate_parent_watch_handle(int(child._handle))
            request = {"type": "broker_start", "request_id": "a" * 43, "parent_pid": os.getpid(),
                       "parent_created": current_windows_creation_time(), "parent_watch_handle": handle}
            output, _ = child.communicate(json.dumps(request) + "\n", timeout=10)
            assert child.returncode == 0
            assert json.loads(output) == {"type": "provider_request", "request_id": "a" * 43}
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
