"""Hosted-only, synthetic protocol matrix for the protected packaged workers."""
from __future__ import annotations

import json
import os
from pathlib import Path

from omnix.process_identity import current_windows_creation_time
from omnix.windows_lpac_diagnostics import classify_lpac_boot
from omnix.windows_lpac_worker import ImmutableRuntimeError

if __package__:
    from .check_packaged_lpac_protocol_boundaries import _run_case, _unique_response_fields, protocol_cases
    from .check_packaged_lpac_worker import _probe_request
else:
    from check_packaged_lpac_protocol_boundaries import _run_case, _unique_response_fields, protocol_cases
    from check_packaged_lpac_worker import _probe_request

CASES = ("provider-parent-valid", "provider-parent-forged", "provider-handle-invalid",
         "guardian-inert-source", "guardian-extra-authority", "guardian-duplicate-field",
         "broker-parent-valid", "broker-parent-forged")
RESULTS = ("passed", "boot_failed", "response_mismatch", "launch_failed", "not_run")
STAGES = ("none", "bootloader", "pre_protocol", "worker_protocol", "unexpected_stdout", "unavailable")
CATEGORIES = ("none", "python_runtime_load", "bundle_or_archive", "python_import", "access_denied",
              "dependency_load", "pyinstaller_bootloader", "unclassified", "unavailable")


def matrix_cases(pid: int, created: int):
    def encoded(value):
        return json.dumps(value, separators=(",", ":")).encode() + b"\n"

    for case in ("parent-valid", "parent-forged", "handle-invalid"):
        _, expected = _probe_request(case, 1, pid, created)
        def request(handle, case=case):
            value, _ = _probe_request(case, handle, pid, created)
            return encoded(value)
        yield ("provider-" + case, "--provider-worker", request, True, 1, expected)
    for label, argument, request, code, expected in protocol_cases(pid, created):
        if label.startswith("guardian-"):
            yield label, argument, request, False, code, expected
    for forged in (False, True):
        def broker(handle, forged=forged):
            if not handle:
                raise ValueError("parent watch unavailable")
            return encoded({"type": "broker_start", "request_id": "a" * 43, "parent_pid": pid,
                            "parent_created": created + int(forged), "parent_watch_handle": handle})
        expected = ({"type": "error", "error": "Provider broker handshake failed"} if forged else
                    {"type": "provider_request", "request_id": "a" * 43})
        yield "broker-parent-" + ("forged" if forged else "valid"), "--provider-broker-worker", broker, True, int(forged), expected


def classify_response(code: int, output: bytes, error: bytes, expected_code: int, expected: dict) -> tuple[str, str, str]:
    """Return fixed categories only; never forward output, input or exception text."""
    if (len(output) <= 4096 and len(error) <= 4096 and code == expected_code
            and b"synthetic-" not in output + error):
        try:
            if json.loads(output, object_pairs_hook=_unique_response_fields) == expected:
                return "passed", "none", "none"
        except (ValueError, UnicodeError):
            pass
    diagnostic = classify_lpac_boot(error, output, code, "exit")
    stage = diagnostic["stage"]
    category = diagnostic["stderr_category"]
    return ("boot_failed" if not output else "response_mismatch",
            stage if stage in STAGES else "unavailable",
            category if category in CATEGORIES else "unavailable")


def run_matrix(bundle: Path, run=_run_case, created: int | None = None) -> list[tuple[str, str, str, str]]:
    """Stop repeating a worker class after a boot/launch failure."""
    if created is None:
        created = current_windows_creation_time()
    blocked = set()
    results = []
    for label, argument, request, watch, code, expected in matrix_cases(os.getpid(), created):
        if argument in blocked:
            result = ("not_run", "unavailable", "unavailable")
        else:
            try:
                actual, output, error = run(bundle / "omnix-backend.exe", argument, request,
                                            parent_watch=watch, immutable_runtime=True)
                result = classify_response(actual, output, error, code, expected)
            except (OSError, RuntimeError, ValueError, TimeoutError, ImmutableRuntimeError):
                result = ("launch_failed", "unavailable", "unavailable")
            if result[0] in ("boot_failed", "launch_failed"):
                blocked.add(argument)
        results.append((label, *result))
    return results


def main() -> int:
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC") != "1"):
        raise SystemExit("hosted immutable experiment required")
    bundle = Path(os.environ["OMNIX_LPAC_ONEDIR"]).resolve(strict=True)
    results = run_matrix(bundle)
    for label, result, stage, category in results:
        print(f"LPAC worker matrix: case={label} result={result} stage={stage} category={category}")
    return 0 if len(results) == len(CASES) and all(result == "passed" for _, result, _, _ in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
