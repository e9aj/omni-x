"""Controlled packaged Guardian LPAC boot check with synthetic source only."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from omnix.windows_lpac_worker import ImmutableRuntimeError, LpacWorker
from omnix.windows_lpac_diagnostics import classify_lpac_boot


def check_guardian_worker(bundle: Path, *, immutable_runtime: bool = False) -> None:
    if os.name != "nt":
        raise RuntimeError("packaged Guardian LPAC check requires Windows")
    import msvcrt

    bundle = bundle.resolve(strict=True)
    executable = bundle / "omnix-backend.exe"
    if not executable.is_file() or not (bundle / "_internal").is_dir():
        raise RuntimeError("packaged onedir backend is unavailable")
    source = 'password = "synthetic-placeholder"\n'
    request = json.dumps({"version": 1, "kind": "python_secret_candidates", "source": source},
                         separators=(",", ":")).encode("utf-8") + b"\n"
    expected = {"version": 1, "sha256": hashlib.sha256(source.encode()).hexdigest(),
                "line_count": 1, "lines": [1]}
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
        with LpacWorker(executable, ("--guardian-secret-worker",), ipc_handles=handles, stage_bundle=True,
                        immutable_runtime=immutable_runtime) as worker:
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
                os.write(parent_stdin, request)
            except BrokenPipeError:
                pass  # The exact exit assertion exposes a failed image load.
            phase = "write"
            close_fd(parent_stdin)
            code = worker.wait(30_000)
            phase = "exit"
            output = os.read(parent_stdout, 4096)
            error_output = os.read(parent_stderr, 4096)  # Never print raw paths or source.
        phase = "response"
        if code != 0:
            raise RuntimeError("packaged Guardian worker did not complete")
        if json.loads(output) != expected:
            raise RuntimeError("packaged Guardian worker returned invalid or unredacted metadata")
    except ImmutableRuntimeError:
        raise
    except Exception:
        diagnostic = classify_lpac_boot(error_output, output, code, phase)
        if immutable_runtime:
            print("Immutable Guardian boot categories: " + json.dumps(diagnostic, sort_keys=True))
        raise RuntimeError(f"packaged Guardian LPAC exact-response check failed: {json.dumps(diagnostic, sort_keys=True)}") from None
    finally:
        for fd in tuple(opened):
            close_fd(fd)


if __name__ == "__main__":
    selected = os.environ.get("OMNIX_LPAC_ONEDIR")
    if not selected:
        raise SystemExit("OMNIX_LPAC_ONEDIR must name the built onedir backend")
    check_guardian_worker(Path(selected))
    print("LPAC packaged Guardian worker metadata path passed")
