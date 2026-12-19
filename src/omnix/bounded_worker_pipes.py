"""Bounded duplex IPC for an owned worker with a close-on-failure lifetime."""
from __future__ import annotations

import os
import threading
import time

from .windows_lpac_worker import LpacUnavailable


def exchange_owned_pipes(worker, request: bytes, stdin: int, stdout: int, stderr: int,
                         *, timeout: float = 30.0, cancel_event=None, deadline: float | None = None) -> bytes:
    """After validation, take ownership of the three parent descriptors.

    The worker must implement wait(milliseconds) and close(), with close stopping
    the owned process. No stream contents are included in errors.
    """
    descriptors = (stdin, stdout, stderr)
    if (not isinstance(request, bytes) or not request or len(request) > 1_100_000
            or len(set(descriptors)) != 3 or not 0 < timeout <= 30
            or cancel_event is not None and not callable(getattr(cancel_event, "is_set", None))
            or deadline is not None and (type(deadline) not in (int, float) or not 0 < deadline <= 1e15)):
        raise ValueError("invalid bounded worker exchange")
    errors = threading.Event()
    output: list[bytes] = []
    threads: list[threading.Thread] = []
    started: set[int] = set()

    def write() -> None:
        try:
            remaining = memoryview(request)
            while remaining:
                count = os.write(stdin, remaining)
                if count <= 0:
                    raise OSError("pipe closed")
                remaining = remaining[count:]
        except OSError:
            errors.set()
        finally:
            os.close(stdin)

    def read(fd: int, keep: bool) -> None:
        try:
            data = bytearray()
            while True:
                chunk = os.read(fd, 4097 - len(data))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > 4096:
                    errors.set()
                    return
            if keep:
                output.append(bytes(data))
        except OSError:
            errors.set()
        finally:
            os.close(fd)

    jobs = ((stdin, write, ()), (stdout, read, (stdout, True)), (stderr, read, (stderr, False)))
    exchange_deadline = deadline
    try:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Task cancelled")
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("Owned worker exchange exceeded its deadline")
        for fd, target, args in jobs:
            thread = threading.Thread(target=target, args=args, daemon=True)
            thread.start()
            started.add(fd)
            threads.append(thread)
        deadline = time.monotonic() + timeout
        if exchange_deadline is not None:
            deadline = min(deadline, exchange_deadline)
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Task cancelled")
            if errors.is_set():
                raise LpacUnavailable("Guardian isolated IPC failed")
            if time.monotonic() >= deadline:
                raise TimeoutError("Guardian isolated IPC exceeded its deadline")
            try:
                code = worker.wait(min(100, max(1, int((deadline - time.monotonic()) * 1000))))
                break
            except TimeoutError:
                continue
        for thread in threads:
            thread.join(timeout=2)
        if code != 0 or errors.is_set() or any(thread.is_alive() for thread in threads) or len(output) != 1:
            raise LpacUnavailable("Guardian isolated worker did not complete its bounded exchange")
        return output[0]
    except BaseException:
        worker.close()
        raise
    finally:
        for fd in descriptors:
            if fd not in started:
                os.close(fd)
        for thread in threads:
            thread.join(timeout=2)
