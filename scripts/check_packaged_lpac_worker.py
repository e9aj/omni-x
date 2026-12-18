"""Controlled packaged LPAC provider-worker boot check; no inference or credentials.

Set OMNIX_LPAC_ONEDIR to the exact built onedir folder. This does not enable
LPAC product routing: it proves only that the real worker image can load,
receive a bounded request through explicit pipes, and reject invalid input.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from omnix.windows_lpac_worker import LpacWorker
from omnix.windows_lpac_diagnostics import classify_lpac_boot


def check_packaged_worker(bundle: Path) -> None:
    if os.name != "nt":
        raise RuntimeError("packaged LPAC worker check requires Windows")
    import msvcrt
    bundle = bundle.resolve(strict=True)
    executable = bundle / "omnix-backend.exe"
    if not executable.is_file() or not (bundle / "_internal").is_dir():
        raise RuntimeError("packaged onedir backend is unavailable")

    opened: set[int] = set()

    def pipe() -> tuple[int, int]:
        pair = os.pipe()
        opened.update(pair)
        return pair

    def close_fd(fd: int) -> None:
        if fd in opened:
            os.close(fd)
            opened.remove(fd)

    phase, code, output, error_output = "launch", -1, b"", b""
    try:
        child_stdin, parent_stdin = pipe()
        parent_stdout, child_stdout = pipe()
        parent_stderr, child_stderr = pipe()
        for fd in (child_stdin, child_stdout, child_stderr):
            os.set_inheritable(fd, True)
        handles = tuple(msvcrt.get_osfhandle(fd) for fd in (child_stdin, child_stdout, child_stderr))
        with LpacWorker(executable, ("--provider-worker",), ipc_handles=handles, stage_bundle=True) as worker:
            phase = "started"
            if os.environ.get("OMNIX_LPAC_TRACE_ACTIVE") == "1" and worker.pid:
                try:
                    with (Path(os.environ["RUNNER_TEMP"]) / "omnix-lpac-worker-pids.txt").open("a", encoding="ascii") as trace_pids:
                        trace_pids.write(f"{worker.pid}\n")
                except (KeyError, OSError):
                    pass  # Diagnostics must not change the exact worker assertion.
            for fd in (child_stdin, child_stdout, child_stderr):
                close_fd(fd)
            try:
                os.write(parent_stdin, b'{"parent_pid":0}\n')
            except BrokenPipeError:
                pass  # The exact exit/status check below exposes failed image load.
            phase = "write"
            close_fd(parent_stdin)
            code = worker.wait(30_000)
            phase = "exit"
            output = os.read(parent_stdout, 4096)
            error_output = os.read(parent_stderr, 4096)  # Never print raw worker output.
        phase = "response"
        if code != 1:
            raise RuntimeError("packaged worker never reached the governed input path")
        if json.loads(output) != {"type": "error", "error": "Provider worker parent is unavailable"}:
            raise RuntimeError("packaged worker did not return the expected redacted invalid-input response")
    except Exception:
        diagnostic = classify_lpac_boot(error_output, output, code, phase)
        raise RuntimeError(f"packaged provider LPAC exact-response check failed: {json.dumps(diagnostic, sort_keys=True)}") from None
    finally:
        for fd in tuple(opened):
            close_fd(fd)


if __name__ == "__main__":
    selected = os.environ.get("OMNIX_LPAC_ONEDIR")
    if not selected:
        raise SystemExit("OMNIX_LPAC_ONEDIR must name the built onedir backend")
    check_packaged_worker(Path(selected))
    print("LPAC packaged provider-worker invalid-input path passed")
