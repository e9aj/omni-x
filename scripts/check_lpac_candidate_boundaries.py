"""Hosted-only checks for the source-built no-manifest diagnostic candidate.

The exact narrow product image and a separate instrumented image serve distinct
purposes. Only the latter can attempt synthetic OS operations. Neither is shipped.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess

try:
    from .check_packaged_lpac_protocol_boundaries import _run_case, _unique_response_fields
    from .check_packaged_worker_boundaries import _host_environment, boundary_failure, check_worker_boundaries
    from .verify_packaged_isolated_worker import bundle_fingerprints
except ImportError:
    from check_packaged_lpac_protocol_boundaries import _run_case, _unique_response_fields
    from check_packaged_worker_boundaries import _host_environment, boundary_failure, check_worker_boundaries
    from verify_packaged_isolated_worker import bundle_fingerprints


def verify_copy_identity(original: Path, copy: Path, images: tuple[tuple[str, Path], ...]) -> None:
    """Require every copied file to match, except the explicitly replaced images."""
    expected = bundle_fingerprints(original)
    for name, image in images:
        key = (Path("_internal") / name).as_posix()
        if key not in expected:
            raise ValueError("candidate runtime image absent")
        with image.open("rb") as stream:
            expected[key] = (image.stat().st_size, hashlib.file_digest(stream, "sha256").hexdigest())
    if bundle_fingerprints(copy) != expected:
        raise ValueError("candidate bundle identity mismatch")


def rejection_cases() -> tuple:
    """Fixed synthetic requests rejected before any parent watch or authority use."""
    broker = {"type": "broker_start", "request_id": "a" * 43, "parent_pid": 1,
              "parent_created": 1, "parent_watch_handle": 1}
    guardian = {"version": 1, "kind": "python_secret_candidates", "source": "x = 1\n"}

    def encode(value):
        return json.dumps(value, separators=(",", ":")).encode("ascii") + b"\n"

    broker_error = {"type": "error", "error": "Provider broker handshake failed"}
    guardian_error = {"error": "Guardian isolated review failed"}
    return (
        ("broker-extra-authority", "--provider-broker-worker", encode(broker | {"credential": "synthetic"}), broker_error),
        ("broker-invalid-id", "--provider-broker-worker", encode(broker | {"request_id": "!" * 43}), broker_error),
        ("broker-duplicate-field", "--provider-broker-worker", b'{"type":"broker_start","type":"broker_start"}\n', broker_error),
        ("guardian-extra-authority", "--guardian-secret-worker", encode(guardian | {"path": "synthetic"}), guardian_error),
        ("guardian-duplicate-field", "--guardian-secret-worker", b'{"version":1,"version":1}\n', guardian_error),
    )


def _matches_rejection(code: int, output: bytes, error: bytes, expected: dict) -> bool:
    if code != 1 or len(output) > 4096 or len(error) > 4096 or b"synthetic" in output + error:
        return False
    try:
        return json.loads(output, object_pairs_hook=_unique_response_fields) == expected
    except (ValueError, UnicodeError, RecursionError):
        return False


def check_candidate_rejections(bundle: Path) -> None:
    """Require both host and LPAC rejection by the exact narrow worker image."""
    executable = bundle / "omnix-isolated-worker.exe"
    for label, argument, request, expected in rejection_cases():
        host = subprocess.run([str(executable), argument], input=request, capture_output=True,
                              env=_host_environment(), timeout=30, check=False)
        if not _matches_rejection(host.returncode, host.stdout, host.stderr, expected):
            raise ValueError("candidate host rejection failed")
        code, output, error = _run_case(executable, argument, request, immutable_runtime=True)
        if not _matches_rejection(code, output, error, expected):
            raise ValueError("candidate LPAC rejection failed")
        print(f"Candidate protocol rejection: kind={label} result=passed")


def check_instrumented_candidate(bundle: Path) -> None:
    """Scope the existing synthetic probe opt-ins to this hosted invocation."""
    keys = ("OMNIX_LPAC_WORKER_BOUNDARY_DIAGNOSTIC", "OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC")
    previous = {key: os.environ.get(key) for key in keys}
    try:
        for key in keys:
            os.environ[key] = "1"
        try:
            check_worker_boundaries(bundle, immutable_runtime=True)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, KeyError) as error:
            raise boundary_failure("instrumented", error) from None
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def report_boundary_failure(stage: str, error: Exception) -> None:
    failure = boundary_failure(stage, error)
    print(f"Experimental no-DLL-manifest isolated controls: unavailable "
          f"stage={failure.stage} reason={failure.reason}")
