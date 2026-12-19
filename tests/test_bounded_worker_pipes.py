"""Local subprocess fixtures for the bounded, owned Guardian transport."""
import hashlib
import os
import subprocess
import sys

import pytest

from omnix.bounded_worker_pipes import exchange_owned_pipes
from omnix.windows_lpac_worker import LpacUnavailable


class OwnedFixture:
    def __init__(self, source):
        self.process = subprocess.Popen([sys.executable, "-c", source], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        streams = (self.process.stdin, self.process.stdout, self.process.stderr)
        self.descriptors = tuple(os.dup(stream.fileno()) for stream in streams)
        for stream in streams:
            stream.close()

    def wait(self, milliseconds):
        try:
            return self.process.wait(timeout=milliseconds / 1000)
        except subprocess.TimeoutExpired:
            raise TimeoutError from None

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=5)


def test_duplex_exchange_handles_large_request_and_early_stderr():
    worker = OwnedFixture("import sys,hashlib; sys.stderr.buffer.write(b'x'*3000); sys.stderr.flush(); "
                          "data=sys.stdin.buffer.read(); sys.stdout.write(hashlib.sha256(data).hexdigest())")
    request = b"x" * 1_050_000
    try:
        assert exchange_owned_pipes(worker, request, *worker.descriptors, timeout=5) == hashlib.sha256(request).hexdigest().encode()
    finally:
        worker.close()


def test_stalled_worker_is_stopped_before_a_blocked_write_can_hang():
    worker = OwnedFixture("import time; time.sleep(60)")
    with pytest.raises(TimeoutError, match="deadline"):
        exchange_owned_pipes(worker, b"x" * 100_000, *worker.descriptors, timeout=0.2)
    assert worker.process.poll() is not None


def test_oversized_worker_output_is_rejected_and_stopped():
    worker = OwnedFixture("import sys,time; sys.stdout.buffer.write(b'x'*5000); sys.stdout.flush(); time.sleep(60)")
    with pytest.raises(LpacUnavailable, match="IPC failed"):
        exchange_owned_pipes(worker, b"request", *worker.descriptors, timeout=5)
    assert worker.process.poll() is not None
