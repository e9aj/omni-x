"""Exercise owned worker lifetime with synthetic local processes, without LPAC."""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import threading
import time

import pytest

from omnix.owned_guardian_exchange import _exchange_owned
from omnix.windows_lpac_worker import LpacUnavailable


class FixtureWorker:
    def __init__(self, fds, code, *, on_wait=None):
        self.process = subprocess.Popen([sys.executable, "-c", code],
                                        stdin=fds[0], stdout=fds[1], stderr=fds[2])
        self.on_wait = on_wait
        self.closed = False

    def wait(self, milliseconds):
        if self.on_wait:
            self.on_wait()
        try:
            return self.process.wait(timeout=milliseconds / 1000)
        except subprocess.TimeoutExpired:
            raise TimeoutError from None

    def close(self):
        if not self.closed:
            self.closed = True
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait(timeout=5)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


def test_one_shot_duplex_exchange_closes_worker():
    workers = []

    def launch(fds):
        worker = FixtureWorker(fds, "import sys,hashlib; data=sys.stdin.buffer.read(); "
                                   "sys.stdout.write(hashlib.sha256(data).hexdigest())")
        workers.append(worker)
        return worker

    request = b"x" * 900_000 + b"\n"
    assert _exchange_owned(request, launch) == hashlib.sha256(request).hexdigest().encode()
    assert workers[0].closed and workers[0].process.poll() == 0


@pytest.mark.parametrize("payload", [b"", b"no-newline", b"a\nb\n", b"x" * 1_100_001 + b"\n"])
def test_invalid_request_never_launches(payload):
    with pytest.raises(LpacUnavailable, match="invalid"):
        _exchange_owned(payload, lambda _fds: pytest.fail("launched"))


@pytest.mark.parametrize("deadline", [float("nan"), float("inf"), True, -1, "5"])
def test_invalid_deadline_never_launches(deadline):
    with pytest.raises(LpacUnavailable, match="invalid"):
        _exchange_owned(b"{}\n", lambda _fds: pytest.fail("launched"), deadline=deadline)


def test_cancel_before_launch_or_during_launch_closes_worker():
    event = threading.Event()
    event.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        _exchange_owned(b"{}\n", lambda _fds: pytest.fail("launched"), cancel_event=event)
    event.clear()
    workers = []

    def launch(fds):
        worker = FixtureWorker(fds, "import time; time.sleep(60)")
        workers.append(worker)
        event.set()
        return worker

    with pytest.raises(RuntimeError, match="cancelled"):
        _exchange_owned(b"{}\n", launch, cancel_event=event)
    assert workers[0].closed and workers[0].process.poll() is not None


def test_cancel_during_exchange_stops_worker():
    event = threading.Event()
    workers = []

    def launch(fds):
        worker = FixtureWorker(fds, "import time; time.sleep(60)", on_wait=event.set)
        workers.append(worker)
        return worker

    with pytest.raises(RuntimeError, match="cancelled"):
        _exchange_owned(b"x" * 900_000 + b"\n", launch, cancel_event=event)
    assert workers[0].closed and workers[0].process.poll() is not None


def test_deadline_stops_stalled_worker():
    workers = []

    def launch(fds):
        worker = FixtureWorker(fds, "import time; time.sleep(60)")
        workers.append(worker)
        return worker

    with pytest.raises(TimeoutError, match="deadline"):
        _exchange_owned(b"{}\n", launch, deadline=time.monotonic() + 0.5)
    assert workers[0].closed and workers[0].process.poll() is not None


def test_launch_failure_closes_all_owned_descriptors(monkeypatch):
    original_pipe = os.pipe
    opened = []

    def tracked_pipe():
        pair = original_pipe()
        opened.extend(pair)
        return pair

    monkeypatch.setattr(os, "pipe", tracked_pipe)
    with pytest.raises(OSError, match="fixture"):
        _exchange_owned(b"{}\n", lambda _fds: (_ for _ in ()).throw(OSError("fixture")))
    assert len(opened) == 6
    for fd in opened:
        with pytest.raises(OSError):
            os.fstat(fd)


def test_oversized_worker_response_fails_closed():
    workers = []

    def launch(fds):
        worker = FixtureWorker(fds, "import sys,time; sys.stdout.buffer.write(b'x'*5000); "
                                     "sys.stdout.flush(); time.sleep(60)")
        workers.append(worker)
        return worker

    with pytest.raises(LpacUnavailable):
        _exchange_owned(b"{}\n", launch)
    assert workers[0].closed and workers[0].process.poll() is not None
