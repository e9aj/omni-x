"""Hosted-only build and test of the narrow, unrouted worker entry point.

The product still uses its existing launcher. No provider client, credentials,
network capability or modified image is supplied to this candidate.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

try:
    from .cleanup_lpac_cpython_experiment import create_experiment, remove_experiment
    from .check_packaged_lpac_protocol_boundaries import _run_case, _unique_response_fields
    from .check_packaged_lpac_immutable import check_native_access, failure_category
    from .check_packaged_worker_boundaries import _host_environment
    from .verify_packaged_isolated_worker import verify_archive, _REQUIRED, NETWORK_EXCLUDES
except ImportError:
    from cleanup_lpac_cpython_experiment import create_experiment, remove_experiment
    from check_packaged_lpac_protocol_boundaries import _run_case, _unique_response_fields
    from check_packaged_lpac_immutable import check_native_access, failure_category
    from check_packaged_worker_boundaries import _host_environment
    from verify_packaged_isolated_worker import verify_archive, _REQUIRED, NETWORK_EXCLUDES

from omnix.process_identity import current_windows_creation_time, duplicate_parent_watch_handle
from omnix.windows_lpac_diagnostics import classify_lpac_boot

def _encode(value: dict) -> bytes:
    return json.dumps(value, separators=(",", ":")).encode("ascii") + b"\n"


def response_category(output: bytes, expected: dict) -> str:
    """Classify a bounded response without publishing worker-controlled data."""
    if not output:
        return "empty"
    if len(output) > 4096:
        return "oversize"
    try:
        value = json.loads(output, object_pairs_hook=_unique_response_fields)
        matches = (json.dumps(value, sort_keys=True, allow_nan=False)
                   == json.dumps(expected, sort_keys=True, allow_nan=False))
    except (ValueError, UnicodeError, RecursionError):
        return "invalid_json"
    return "expected" if matches else "other_json"


def exit_category(code: int) -> str:
    """Map only known process statuses to fixed diagnostic labels."""
    return {0: "success", 1: "application_error", 2: "route_rejected",
            0xC0000135: "dependency_missing", 0xC0000022: "access_denied",
            0xC0000142: "dll_initialisation_failed", 0xC0000005: "access_violation"}.get(
                code & 0xFFFFFFFF, "other_exit")


def _broker_request(handle: int, created: int, forged: bool) -> bytes:
    if type(handle) is not int or handle <= 0:
        raise ValueError("parent handle unavailable")
    return _encode({"type": "broker_start", "request_id": "a" * 43, "parent_pid": os.getpid(),
                    "parent_created": created + int(forged), "parent_watch_handle": handle})


def _host_broker(executable: Path, created: int) -> None:
    """Prove the exact broker handshake with an owned host child."""
    with subprocess.Popen([str(executable), "--provider-broker-worker"], env=_host_environment(), stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        try:
            handle = duplicate_parent_watch_handle(process._handle)
            output, error = process.communicate(_broker_request(handle, created, False), timeout=30)
            if (process.returncode != 0 or len(output) > 4096 or len(error) > 4096
                    or response_category(output, {"type": "provider_request", "request_id": "a" * 43}) != "expected"):
                raise ValueError("host broker control failed")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)


def check_candidate(bundle: Path, *, packaged: bool = False, winsock_diagnostic: bool = False) -> bool:
    """Run exact local-only controls and isolated broker/Guardian journeys."""
    executable = bundle / ("omnix-isolated-worker.exe" if packaged else "omnix-backend.exe")
    created = current_windows_creation_time()
    source = 'password = "synthetic-placeholder"\n'
    guardian = _encode({"version": 1, "kind": "python_secret_candidates", "source": source})
    expected_guardian = {"version": 1, "sha256": hashlib.sha256(source.encode()).hexdigest(),
                         "line_count": 1, "lines": [1]}
    host = subprocess.run([str(executable), "--guardian-secret-worker"], input=guardian,
                          capture_output=True, env=_host_environment(), timeout=30, check=False)
    if (host.returncode != 0 or len(host.stdout) > 4096 or len(host.stderr) > 4096
            or response_category(host.stdout, expected_guardian) != "expected"):
        raise ValueError("host Guardian control failed")
    _host_broker(executable, created)
    rejected = subprocess.run([str(executable), "--provider-worker"], input=b"", capture_output=True,
                              env=_host_environment(), timeout=30, check=False)
    if rejected.returncode != 2 or rejected.stdout:
        raise ValueError("provider entry unexpectedly available")
    print("Minimal worker host controls: guardian=passed broker=passed provider_entry=denied")
    success = True
    for label, argument, request, code, expected in (
        ("guardian", "--guardian-secret-worker", guardian, 0, expected_guardian),
        ("broker", "--provider-broker-worker", lambda h: _broker_request(h, created, False), 0,
         {"type": "provider_request", "request_id": "a" * 43}),
        ("broker-forged-parent", "--provider-broker-worker", lambda h: _broker_request(h, created, True), 1,
         {"type": "error", "error": "Provider broker handshake failed"}),
    ):
        try:
            token_evidence = []
            actual_code, output, error = _run_case(executable, argument, request,
                parent_watch=callable(request), immutable_runtime=True, token_evidence=token_evidence)
            if len(token_evidence) != 1 or token_evidence[0] != (
                    "file_read", "file_write", "process_create_thread", "process_vm_write"):
                raise ValueError("synthetic worker token evidence unavailable")
            print(f"Minimal worker synthetic token boundaries: kind={label} result=passed")
            response = response_category(output, expected)
            if actual_code != code or response != "expected" or len(error) > 4096:
                details = classify_lpac_boot(error, output, actual_code, "exit")
                keys = ("stage", "stderr_category", "loadlibrary_cause", "fatal_traceback", "fatal_error",
                        "fatal_site", "fatal_import_reason", "fatal_wsa_status", "fatal_wsa_error")
                print(f"Minimal worker boot: kind={label} exit={exit_category(actual_code)} response={response} "
                      + " ".join(f"{key}={details[key]}" for key in keys))
                raise ValueError("invalid response")
        except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
            success = False
            print(f"Minimal worker: kind={label} result=failed category={failure_category(error)}")
        else:
            print(f"Minimal worker: kind={label} result=passed")
    try:
        check_native_access(bundle, winsock_diagnostic=winsock_diagnostic)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError):
        print("Minimal worker native-access result=failed")
        success = False
    else:
        print("Minimal worker native-access result=passed")
    return success


def main() -> int:
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_MINIMAL_WORKER") != "1" or not os.environ.get("RUNNER_TEMP")):
        print("Minimal worker probe: hosted opt-in required")
        return 1
    if sys.argv[1:] not in ([], ["--packaged"]):
        print("Minimal worker probe: unsupported selection")
        return 1
    if importlib.metadata.version("PyInstaller") != "6.22.3":
        print("Minimal worker probe: pinned build tool required")
        return 1
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    identity = uuid.uuid4().hex
    root = temp / ("omnix-cpython-experiment-" + identity)
    created = success = False
    previous = os.environ.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC")
    try:
        create_experiment(root, temp, identity)
        created = True
        repo = Path(__file__).resolve().parents[1]
        packaged = sys.argv[1:] == ["--packaged"]
        if packaged:
            # This is the exact staged resource included in the installer.
            bundle = (repo / "desktop" / "src-tauri" / "binaries" / "isolated-worker").resolve(strict=True)
            executable = bundle / "omnix-isolated-worker.exe"
        else:
            env = dict(os.environ, PYTHONNOUSERSITE="1", PYINSTALLER_CONFIG_DIR=str(root / "cache"))
            env.pop("PYTHONPATH", None)
            excludes = [part for module in NETWORK_EXCLUDES for part in ("--exclude-module", module)]
            result = subprocess.run([sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", "--noupx", *excludes,
                "--onedir", "--name", "omnix-backend", "--paths", str(repo / "src"), "--distpath", str(root / "dist"),
                "--workpath", str(root / "work"), "--specpath", str(root / "spec"), str(repo / "src" / "omnix_isolated_entry.py")],
                cwd=repo, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=420, check=False)
            if result.returncode != 0:
                raise ValueError("candidate build failed")
            bundle = root / "dist" / "omnix-backend"
            executable = bundle / "omnix-backend.exe"
        verify_archive(executable)
        print("Minimal worker archive: narrow module graph verified")
        os.environ["OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"] = "1"
        success = check_candidate(bundle, packaged=packaged)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, importlib.metadata.PackageNotFoundError):
        print("Minimal worker probe: unavailable")
    finally:
        if previous is None:
            os.environ.pop("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC", None)
        else:
            os.environ["OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"] = previous
        if created:
            try:
                remove_experiment(root, temp, identity)
            except (OSError, ValueError):
                print("Minimal worker probe cleanup: unverified")
                success = False
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
