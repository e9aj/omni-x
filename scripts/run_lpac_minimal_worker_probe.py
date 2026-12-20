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
    from .check_packaged_lpac_protocol_boundaries import _run_case
    from .check_packaged_lpac_immutable import check_native_access
except ImportError:
    from cleanup_lpac_cpython_experiment import create_experiment, remove_experiment
    from check_packaged_lpac_protocol_boundaries import _run_case
    from check_packaged_lpac_immutable import check_native_access

from omnix.process_identity import current_windows_creation_time, duplicate_parent_watch_handle
from omnix.windows_lpac_diagnostics import classify_lpac_boot

_FORBIDDEN = {"omnix.desktop_server", "omnix.providers", "omnix.provider_worker", "omnix.lpac_provider_broker"}
_REQUIRED = {"omnix.lpac_provider_worker", "omnix.guardian_isolated_worker", "omnix.worker_parent_watch"}


def verify_archive(executable: Path, reader_factory=None) -> None:
    """Inspect the locally built archive index without executing code from it."""
    if reader_factory is None:
        from PyInstaller.archive.readers import CArchiveReader
        reader_factory = CArchiveReader
    reader = reader_factory(str(executable))
    if "pyi_rth_multiprocessing" in reader.toc:
        raise ValueError("multiprocessing runtime hook present")
    archives = [name for name, entry in reader.toc.items() if len(entry) == 5 and entry[4] == "z"]
    if len(archives) != 1:
        raise ValueError("embedded module index unavailable")
    modules = reader.open_embedded_archive(archives[0]).toc
    if not _REQUIRED.issubset(modules) or _FORBIDDEN.intersection(modules):
        raise ValueError("unexpected product module graph")


def _encode(value: dict) -> bytes:
    return json.dumps(value, separators=(",", ":")).encode("ascii") + b"\n"


def _broker_request(handle: int, created: int, forged: bool) -> bytes:
    if type(handle) is not int or handle <= 0:
        raise ValueError("parent handle unavailable")
    return _encode({"type": "broker_start", "request_id": "a" * 43, "parent_pid": os.getpid(),
                    "parent_created": created + int(forged), "parent_watch_handle": handle})


def _host_broker(executable: Path, created: int) -> None:
    """Prove the exact broker handshake with an owned host child."""
    with subprocess.Popen([str(executable), "--provider-broker-worker"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        try:
            handle = duplicate_parent_watch_handle(process._handle)
            output, error = process.communicate(_broker_request(handle, created, False), timeout=30)
            if (process.returncode != 0 or len(output) > 4096 or len(error) > 4096
                    or json.loads(output) != {"type": "provider_request", "request_id": "a" * 43}):
                raise ValueError("host broker control failed")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)


def check_candidate(bundle: Path) -> bool:
    """Run exact local-only controls and isolated broker/Guardian journeys."""
    executable = bundle / "omnix-backend.exe"
    created = current_windows_creation_time()
    source = 'password = "synthetic-placeholder"\n'
    guardian = _encode({"version": 1, "kind": "python_secret_candidates", "source": source})
    expected_guardian = {"version": 1, "sha256": hashlib.sha256(source.encode()).hexdigest(),
                         "line_count": 1, "lines": [1]}
    host = subprocess.run([str(executable), "--guardian-secret-worker"], input=guardian,
                          capture_output=True, timeout=30, check=False)
    if (host.returncode != 0 or len(host.stdout) > 4096 or len(host.stderr) > 4096
            or json.loads(host.stdout) != expected_guardian):
        raise ValueError("host Guardian control failed")
    _host_broker(executable, created)
    rejected = subprocess.run([str(executable), "--provider-worker"], input=b"", capture_output=True,
                              timeout=30, check=False)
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
            actual_code, output, error = _run_case(executable, argument, request,
                parent_watch=callable(request), immutable_runtime=True)
            if (actual_code != code or len(output) > 4096 or len(error) > 4096
                    or json.loads(output) != expected):
                details = classify_lpac_boot(error, output, actual_code, "exit")
                keys = ("fatal_traceback", "fatal_error", "fatal_site", "fatal_import_reason", "fatal_wsa_status", "fatal_wsa_error")
                print(f"Minimal worker boot: kind={label} " + " ".join(f"{key}={details[key]}" for key in keys))
                raise ValueError("invalid response")
        except (ValueError, OSError, RuntimeError, subprocess.SubprocessError):
            success = False
            print(f"Minimal worker: kind={label} result=failed")
        else:
            print(f"Minimal worker: kind={label} result=passed")
    try:
        check_native_access(bundle)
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
        env = dict(os.environ, PYTHONNOUSERSITE="1", PYINSTALLER_CONFIG_DIR=str(root / "cache"))
        env.pop("PYTHONPATH", None)
        result = subprocess.run([sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", "--noupx",
            "--onedir", "--name", "omnix-backend", "--paths", str(repo / "src"), "--distpath", str(root / "dist"),
            "--workpath", str(root / "work"), "--specpath", str(root / "spec"), str(repo / "src" / "omnix_isolated_entry.py")],
            cwd=repo, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=420, check=False)
        if result.returncode != 0:
            raise ValueError("candidate build failed")
        bundle = root / "dist" / "omnix-backend"
        verify_archive(bundle / "omnix-backend.exe")
        print("Minimal worker archive: narrow module graph verified")
        os.environ["OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"] = "1"
        success = check_candidate(bundle)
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
