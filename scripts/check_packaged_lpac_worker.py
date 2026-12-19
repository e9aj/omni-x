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

from omnix.windows_lpac_worker import ImmutableRuntimeError, LpacWorker
from omnix.windows_lpac_diagnostics import classify_lpac_boot
from omnix.process_identity import current_windows_creation_time
from omnix.providers import PROVIDERS


_PROBE_PROVIDER = "omnix-invalid-lpac-probe"
_CASES = ("legacy-invalid", "parent-valid", "parent-forged", "handle-invalid")


def _probe_request(case: str, handle: int | None, pid: int, created: int) -> tuple[dict, dict]:
    """Synthetic, non-network request and its exact expected response."""
    parent_error = {"type": "error", "error": "Provider worker parent is unavailable"}
    if case == "legacy-invalid":
        return {"parent_pid": 0}, parent_error
    if case not in _CASES or type(handle) is not int or handle <= 0 or pid <= 0 or created <= 0:
        raise ValueError("invalid LPAC parent-watch probe")
    request = {"parent_pid": pid, "parent_created": created, "parent_watch_handle": handle,
               "settings": {"provider": _PROBE_PROVIDER}, "credential": None, "messages": [], "stream": False}
    if case == "parent-forged":
        request["parent_created"] += 1
    if case == "handle-invalid":
        request["parent_watch_handle"] = 0
    if case != "parent-valid":
        return request, parent_error
    # The deliberately unknown provider is rejected by ModelClient before
    # credential lookup or network access, after parent supervision starts.
    expected = {"type": "error", "error": f"Unknown provider '{_PROBE_PROVIDER}'. Supported: {', '.join(PROVIDERS)}"}
    return request, expected


def _check_packaged_case(bundle: Path, case: str, *, immutable_runtime: bool = False) -> None:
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
        with LpacWorker(executable, ("--provider-worker",), ipc_handles=handles, stage_bundle=True,
                        immutable_runtime=immutable_runtime,
                        parent_watch=case != "legacy-invalid") as worker:
            phase = "started"
            if os.environ.get("OMNIX_LPAC_TRACE_ACTIVE") == "1" and worker.pid:
                try:
                    with (Path(os.environ["RUNNER_TEMP"]) / "omnix-lpac-worker-pids.txt").open("a", encoding="ascii") as trace_pids:
                        trace_pids.write(f"{worker.pid}\n")
                except (KeyError, OSError):
                    pass  # Diagnostics must not change the exact worker assertion.
            for fd in (child_stdin, child_stdout, child_stderr):
                close_fd(fd)
            request, expected = _probe_request(case, worker.parent_watch_handle, os.getpid(), current_windows_creation_time())
            try:
                data = json.dumps(request, separators=(",", ":")).encode("ascii") + b"\n"
                while data:
                    written = os.write(parent_stdin, data)
                    if written <= 0:
                        raise OSError("probe pipe write failed")
                    data = data[written:]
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
        if json.loads(output) != expected:
            raise RuntimeError("packaged worker did not return the exact expected probe response")
    except ImmutableRuntimeError:
        raise
    except Exception:
        diagnostic = classify_lpac_boot(error_output, output, code, phase)
        if immutable_runtime:
            print("Immutable provider boot categories: " + json.dumps(diagnostic, sort_keys=True))
        raise RuntimeError(f"packaged provider LPAC {case} exact-response check failed: {json.dumps(diagnostic, sort_keys=True)}") from None
    finally:
        for fd in tuple(opened):
            close_fd(fd)


def check_packaged_worker(bundle: Path, *, immutable_runtime: bool = False) -> None:
    for case in _CASES:
        _check_packaged_case(bundle, case, immutable_runtime=immutable_runtime)


if __name__ == "__main__":
    selected = os.environ.get("OMNIX_LPAC_ONEDIR")
    if not selected:
        raise SystemExit("OMNIX_LPAC_ONEDIR must name the built onedir backend")
    check_packaged_worker(Path(selected))
    print("LPAC packaged provider-worker parent-watch and invalid-input paths passed")
