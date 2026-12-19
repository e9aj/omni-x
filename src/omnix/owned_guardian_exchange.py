"""One-shot ownership of the Guardian worker's private, bounded IPC channel.

The caller owns policy admission. This module never accepts worker arguments,
paths or credentials from the request. Launch and staging are synchronous, so
cancellation is checked on both sides of launch and throughout the exchange.
"""
from __future__ import annotations

import math
import os
import sys
import time
from pathlib import Path

from .bounded_worker_pipes import exchange_owned_pipes
from .guardian_isolated_worker import MAX_REQUEST_BYTES
from .windows_lpac_worker import LpacUnavailable, LpacWorker


def _check_active(cancel_event, deadline: float) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Task cancelled")
    if time.monotonic() >= deadline:
        raise TimeoutError("Guardian isolated IPC exceeded its deadline")


def _exchange_owned(request: bytes, launch, *, cancel_event=None, deadline: float | None = None) -> bytes:
    """Own all descriptors and the launched worker, including on partial failure.

    ``launch`` is an internal parent-side factory, never derived from worker
    input. It must return a context manager whose close terminates the worker.
    """
    if (type(request) is not bytes or not 1 < len(request) <= MAX_REQUEST_BYTES
            or not request.endswith(b"\n") or b"\n" in request[:-1]
            or cancel_event is not None and not callable(getattr(cancel_event, "is_set", None))
            or deadline is not None and (type(deadline) not in (int, float)
                                          or not math.isfinite(deadline) or not 0 < deadline <= 1e15)):
        raise LpacUnavailable("Guardian isolated request is invalid")
    limit = time.monotonic() + 30
    if deadline is not None:
        limit = min(limit, deadline)
    _check_active(cancel_event, limit)
    opened: set[int] = set()

    def pipe() -> tuple[int, int]:
        pair = os.pipe()
        opened.update(pair)
        return pair

    def close(fd: int) -> None:
        if fd in opened:
            opened.remove(fd)
            os.close(fd)

    try:
        child_in, parent_in = pipe()
        parent_out, child_out = pipe()
        parent_err, child_err = pipe()
        child_fds = (child_in, child_out, child_err)
        for fd in child_fds:
            os.set_inheritable(fd, True)
        _check_active(cancel_event, limit)
        with launch(child_fds) as worker:
            _check_active(cancel_event, limit)
            for fd in child_fds:
                close(fd)
            # The duplex transport owns these descriptors after this point.
            opened.difference_update((parent_in, parent_out, parent_err))
            return exchange_owned_pipes(worker, request, parent_in, parent_out, parent_err,
                                        cancel_event=cancel_event, deadline=limit)
    finally:
        for fd in tuple(opened):
            close(fd)


def exchange_guardian_lpac(request: bytes, *, cancel_event=None, deadline: float | None = None) -> bytes:
    """Launch only the packaged Guardian entry point with three explicit pipes.

    The product caller must enforce its separate, hard-off verification gate.
    """
    if os.name != "nt" or not getattr(sys, "frozen", False):
        raise LpacUnavailable("packaged Windows Guardian isolation is unavailable")
    import msvcrt

    executable = Path(sys.executable)
    if executable.name.casefold() != "omnix-backend.exe" or not (executable.parent / "_internal").is_dir():
        raise LpacUnavailable("packaged Windows Guardian worker image is unavailable")

    def launch(fds: tuple[int, int, int]):
        handles = tuple(msvcrt.get_osfhandle(fd) for fd in fds)
        return LpacWorker(executable, ("--guardian-secret-worker",), ipc_handles=handles,
                          stage_bundle=True, product_runtime=True)

    return _exchange_owned(request, launch, cancel_event=cancel_event, deadline=deadline)
