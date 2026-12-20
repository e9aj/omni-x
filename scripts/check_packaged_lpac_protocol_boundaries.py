"""Exercise real packaged LPAC worker protocols with synthetic, local-only inputs.

This does not establish OS isolation. The native fixture tests OS boundaries;
the actual workers intentionally expose no arbitrary file, network or process
probe. No product gate is changed by this diagnostic.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from omnix.windows_lpac_worker import LpacWorker


def _unique_response_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate response field")
        result[key] = value
    return result


def protocol_cases(parent_pid: int, parent_created: int):
    source = 'raise RuntimeError("synthetic-inert-source")\npassword = "synthetic-placeholder"\n'
    valid = {"version": 1, "kind": "python_secret_candidates", "source": source}

    def encode(value):
        return json.dumps(value, separators=(",", ":")).encode() + b"\n"

    guardian_error = {"error": "Guardian isolated review failed"}
    provider_parent_error = {"type": "error", "error": "Provider worker parent is unavailable"}
    provider_invalid = {"type": "error", "error": "Provider request is invalid"}
    # The provider has no credential and no valid route in either case. Even
    # an accidental progression cannot contact a provider.
    provider = {"parent_pid": parent_pid, "parent_created": parent_created,
                "settings": {"provider": "__synthetic_no_route__"}}
    return [
        ("guardian-inert-source", "--guardian-secret-worker", encode(valid), 0,
         {"version": 1, "sha256": hashlib.sha256(source.encode()).hexdigest(),
          "line_count": 2, "lines": [2]}),
        ("guardian-extra-authority", "--guardian-secret-worker",
         encode(valid | {"path": "synthetic-only", "credential": "synthetic-placeholder"}), 1, guardian_error),
        ("guardian-duplicate-field", "--guardian-secret-worker",
         b'{"version":1,"version":1,"kind":"python_secret_candidates","source":"x"}\n', 1, guardian_error),
        ("provider-forged-parent", "--provider-worker",
         encode(provider | {"parent_pid": parent_pid + 1}), 1, provider_parent_error),
        ("provider-missing-credential", "--provider-worker", encode(provider), 1, provider_invalid),
    ]


def _run_case(executable: Path, argument: str, request, *, parent_watch: bool = False,
              immutable_runtime: bool = False, token_evidence: list | None = None,
              diagnostic_attach=None, product_runtime: bool = False, token_check=None) -> tuple[int, bytes, bytes]:
    import msvcrt

    if token_check is not None and (not callable(token_check) or not product_runtime
            or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"):
        raise ValueError("token checks require a hosted product-runtime diagnostic")
    if not callable(request) and (not isinstance(request, bytes) or not request or len(request) > 2048):
        raise ValueError("synthetic protocol request is out of bounds")
    opened: set[int] = set()

    def pipe():
        pair = os.pipe()
        opened.update(pair)
        return pair

    def close(fd):
        if fd in opened:
            os.close(fd)
            opened.remove(fd)

    try:
        child_in, parent_in = pipe()
        parent_out, child_out = pipe()
        parent_err, child_err = pipe()
        for fd in (child_in, child_out, child_err):
            os.set_inheritable(fd, True)
        handles = tuple(msvcrt.get_osfhandle(fd) for fd in (child_in, child_out, child_err))
        with LpacWorker(executable, (argument,), ipc_handles=handles, stage_bundle=True,
                        parent_watch=parent_watch, immutable_runtime=immutable_runtime, product_runtime=product_runtime,
                        capture_token_boundaries=token_evidence is not None,
                        diagnostic_attach=diagnostic_attach) as worker:
            if token_check is not None and token_check(worker._process.hProcess) is not True:
                raise ValueError("hosted worker token check failed")
            if token_evidence is not None:
                if not worker.token_boundaries:
                    raise ValueError("synthetic worker token evidence unavailable")
                token_evidence.append(worker.token_boundaries)
            for fd in (child_in, child_out, child_err):
                close(fd)
            if callable(request):
                request = request(worker.parent_watch_handle)
            if not isinstance(request, bytes) or not request or len(request) > 2048:
                raise ValueError("synthetic protocol request is out of bounds")
            try:
                remaining = memoryview(request)
                while remaining:
                    count = os.write(parent_in, remaining)
                    if count <= 0:
                        raise OSError("worker pipe closed")
                    remaining = remaining[count:]
            except BrokenPipeError:
                pass  # The exit and exact response checks expose early failure.
            close(parent_in)
            code = worker.wait(30_000)
            # Each expected response is tiny. Bound reads and never log either
            # stream. An oversized response blocks or fails the test.
            output = os.read(parent_out, 4097)
            error = os.read(parent_err, 4097)
        return code, output, error
    finally:
        for fd in tuple(opened):
            close(fd)


def check_packaged_protocol(bundle: Path, *, immutable_runtime: bool = False) -> None:
    if os.name != "nt":
        raise RuntimeError("packaged LPAC protocol checks require Windows")
    from omnix.process_identity import current_windows_creation_time

    executable = bundle.resolve(strict=True) / "omnix-backend.exe"
    if not executable.is_file() or not (executable.parent / "_internal").is_dir():
        raise RuntimeError("packaged onedir backend is unavailable")
    for label, argument, request, expected_code, expected in protocol_cases(os.getpid(), current_windows_creation_time()):
        try:
            code, output, error = _run_case(executable, argument, request, immutable_runtime=immutable_runtime)
            if len(output) > 4096 or len(error) > 4096 or code != expected_code:
                raise ValueError("invalid worker exit or output size")
            if json.loads(output, object_pairs_hook=_unique_response_fields) != expected:
                raise ValueError("unexpected worker response")
            if b"synthetic-" in output or b"synthetic-" in error:
                raise ValueError("worker echoed source or fixture data")
        except Exception:
            raise RuntimeError(f"packaged LPAC protocol check failed: {label}") from None
        print(f"Packaged LPAC protocol check passed: {label}")
    # Exercise the actual packaged opaque broker worker without invoking a
    # provider, supplying credentials or enabling the production gate.
    created = current_windows_creation_time()
    request_id = "a" * 43
    for forged in (False, True):
        def request(handle):
            if not handle:
                raise ValueError("synthetic parent watch is unavailable")
            return json.dumps({"type": "broker_start", "request_id": request_id,
                "parent_pid": os.getpid(), "parent_created": created + int(forged),
                "parent_watch_handle": handle}, separators=(",", ":")).encode() + b"\n"
        expected = ({"type": "error", "error": "Provider broker handshake failed"} if forged else
                    {"type": "provider_request", "request_id": request_id})
        try:
            code, output, error = _run_case(executable, "--provider-broker-worker", request,
                                            parent_watch=True, immutable_runtime=immutable_runtime)
            if (code != int(forged) or len(output) > 4096 or len(error) > 4096
                    or json.loads(output, object_pairs_hook=_unique_response_fields) != expected):
                raise ValueError("invalid broker handshake response")
        except Exception:
            label = "forged-parent" if forged else "valid-parent"
            raise RuntimeError(f"packaged LPAC broker handshake unverified: {label}") from None
    print("Packaged LPAC opaque broker handshake checks passed")


if __name__ == "__main__":
    selected = os.environ.get("OMNIX_LPAC_ONEDIR")
    if not selected:
        raise SystemExit("OMNIX_LPAC_ONEDIR must name the built onedir backend")
    check_packaged_protocol(Path(selected))
