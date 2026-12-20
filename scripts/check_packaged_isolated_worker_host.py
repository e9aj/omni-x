"""Hosted-only protocol controls for the exact staged narrow worker image.

These are host positive controls, not LPAC or network isolation evidence.
No provider, credential or external service is contacted.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

if __package__:
    from .run_lpac_minimal_worker_probe import _host_broker, response_category
    from .check_packaged_worker_boundaries import _host_environment
else:
    from run_lpac_minimal_worker_probe import _host_broker, response_category
    from check_packaged_worker_boundaries import _host_environment


def check_host_controls(bundle: Path) -> None:
    from omnix.process_identity import current_windows_creation_time

    executable = bundle.resolve(strict=True) / "omnix-isolated-worker.exe"
    if not executable.is_file():
        raise ValueError("staged worker unavailable")
    source = 'password = "synthetic-placeholder"\n'
    guardian = {"version": 1, "kind": "python_secret_candidates", "source": source}
    expected = {"version": 1, "sha256": hashlib.sha256(source.encode()).hexdigest(), "line_count": 1, "lines": [1]}
    for payload, code, response in (
        (guardian, 0, expected),
        (guardian | {"path": "synthetic"}, 1, {"error": "Guardian isolated review failed"}),
    ):
        request = json.dumps(payload, separators=(",", ":")).encode() + b"\n"
        result = subprocess.run([str(executable), "--guardian-secret-worker"], input=request,
                                capture_output=True, env=_host_environment(), timeout=30, check=False)
        if (result.returncode != code or len(result.stderr) > 4096 or b"synthetic" in result.stderr
                or response_category(result.stdout, response) != "expected"):
            raise ValueError("staged Guardian host control failed")
    _host_broker(executable, current_windows_creation_time())
    rejected = subprocess.run([str(executable), "--provider-worker"], input=b"", capture_output=True,
                              env=_host_environment(), timeout=30, check=False)
    if rejected.returncode != 2 or rejected.stdout or len(rejected.stderr) > 4096:
        raise ValueError("staged worker route rejection failed")


def main() -> int:
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or len(sys.argv) != 2):
        print("Staged worker host controls: hosted Windows runner required")
        return 1
    try:
        check_host_controls(Path(sys.argv[1]))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        print("Staged worker host controls: failed")
        return 1
    print("Staged worker host controls: Guardian valid/rejected, broker and route rejection passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
