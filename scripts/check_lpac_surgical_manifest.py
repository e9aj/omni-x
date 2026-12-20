"""Hosted-only diagnostic of the actual narrow worker with a disposable PE copy.

Only the Python DLL's manifest resource index changes. The modified image is
never shipped or used by the product. Its signature is no longer valid.
"""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

if __package__:
    from .check_lpac_candidate_boundaries import check_candidate_rejections, verify_copy_identity
    from .check_lpac_packaged_backend_candidate import check_packaged_backend
    from .check_lpac_actual_worker_credentials import check_actual_worker_credentials
    from .lpac_loader_images import without_manifest_resource, manifest_differential_images
    from .check_packaged_lpac_worker import _probe_request
    from .check_packaged_lpac_guardian import check_guardian_worker
    from .check_packaged_lpac_worker import _check_packaged_case
    from .check_packaged_worker_boundaries import _host_environment
    from .run_lpac_minimal_worker_probe import check_candidate
    from .run_lpac_socket_dependencies import copy_bundle
    from .verify_packaged_isolated_worker import verify_archive
else:
    from check_lpac_candidate_boundaries import check_candidate_rejections, verify_copy_identity
    from check_lpac_packaged_backend_candidate import check_packaged_backend
    from check_lpac_actual_worker_credentials import check_actual_worker_credentials
    from lpac_loader_images import without_manifest_resource, manifest_differential_images
    from check_packaged_lpac_worker import _probe_request, _check_packaged_case
    from check_packaged_lpac_guardian import check_guardian_worker
    from check_packaged_worker_boundaries import _host_environment
    from run_lpac_minimal_worker_probe import check_candidate
    from run_lpac_socket_dependencies import copy_bundle
    from verify_packaged_isolated_worker import verify_archive


def prepare_copy(source: Path, root: Path, *, executable_name: str = "omnix-isolated-worker.exe") -> Path:
    """Create a new disposable copy and verify its only changed file."""
    original = source / "_internal" / "python313.dll"
    if not 0 < original.stat().st_size <= 64 * 1024 * 1024:
        raise ValueError("invalid runtime size")
    original_bytes = original.read_bytes()
    modified = without_manifest_resource(original_bytes)
    if hashlib.sha256(original_bytes).digest() == hashlib.sha256(modified).digest():
        raise ValueError("manifest copy was unchanged")
    destination = root / "isolated-worker"
    copy_bundle(source, destination, executable_name=executable_name)
    target = destination / "_internal" / "python313.dll"
    if target.read_bytes() != original_bytes:
        raise ValueError("runtime copy mismatch")
    # Replace only the file in the newly created, verified diagnostic copy.
    target.unlink()
    with target.open("xb") as stream:
        stream.write(modified)
    verify_copy_identity(source, destination, (("python313.dll", target),))
    if original.read_bytes() != original_bytes:
        raise ValueError("original runtime changed")
    if executable_name == "omnix-isolated-worker.exe":
        verify_archive(destination / executable_name)
    return destination


def prepare_ctypes_copy(source: Path, root: Path, *, executable_name: str = "omnix-isolated-worker.exe") -> Path:
    """Compare the broker's additional native import in a separate owned copy."""
    destination = prepare_copy(source, root, executable_name=executable_name)
    original = source / "_internal" / "_ctypes.pyd"
    target = destination / "_internal" / "_ctypes.pyd"
    if not 0 < original.stat().st_size <= 64 * 1024 * 1024:
        raise ValueError("invalid extension size")
    original_bytes = original.read_bytes()
    if target.read_bytes() != original_bytes:
        raise ValueError("extension copy mismatch")
    modified = without_manifest_resource(original_bytes)
    if modified == original_bytes:
        raise ValueError("extension manifest copy was unchanged")
    target.unlink()
    with target.open("xb") as stream:
        stream.write(modified)
    verify_copy_identity(source, destination, (
        ("python313.dll", destination / "_internal" / "python313.dll"), ("_ctypes.pyd", target),
    ))
    if original.read_bytes() != original_bytes:
        raise ValueError("original extension changed")
    return destination


def check_full_backend(source: Path, root: Path) -> bool:
    """Exercise the actual packaged provider and Guardian with synthetic requests."""
    candidate = prepare_ctypes_copy(source, root, executable_name="omnix-backend.exe")
    return check_packaged_backend(candidate)


def prepare_socket_copy(source: Path, root: Path) -> Path:
    """Compare the actual backend's socket extension after the same fixed changes.

    This hosted diagnostic copy invalidates signatures and must never be shipped.
    The original runtime and extension files are checked after the comparison copy.
    """
    destination = prepare_ctypes_copy(source, root, executable_name="omnix-backend.exe")
    original = source / "_internal" / "_socket.pyd"
    target = destination / "_internal" / "_socket.pyd"
    if not 0 < original.stat().st_size <= 64 * 1024 * 1024:
        raise ValueError("invalid socket extension size")
    original_bytes = original.read_bytes()
    if target.read_bytes() != original_bytes:
        raise ValueError("socket extension copy mismatch")
    modified = without_manifest_resource(original_bytes)
    if modified == original_bytes:
        raise ValueError("socket extension manifest was unchanged")
    target.unlink()
    with target.open("xb") as stream:
        stream.write(modified)
    verify_copy_identity(source, destination, (
        ("python313.dll", destination / "_internal" / "python313.dll"),
        ("_ctypes.pyd", destination / "_internal" / "_ctypes.pyd"), ("_socket.pyd", target),
    ))
    if original.read_bytes() != original_bytes:
        raise ValueError("original socket extension changed")
    return destination


def check_socket_backend(source: Path, root: Path) -> bool:
    return check_packaged_backend(prepare_socket_copy(source, root))


def prepare_manifest_variant(source: Path, root: Path, label: str, executable: str) -> Path:
    """Change only the Python manifest in an independently verified disposable copy."""
    if label not in ("no-settings", "minimal") or executable not in (
            "omnix-backend.exe", "omnix-isolated-worker.exe"):
        raise ValueError("unsupported manifest experiment")
    original = source / "_internal" / "python313.dll"
    if not 0 < original.stat().st_size <= 64 * 1024 * 1024:
        raise ValueError("invalid runtime size")
    data = original.read_bytes()
    modified = manifest_differential_images(data)[label]
    if modified == data or len(modified) != len(data):
        raise ValueError("invalid manifest variant")
    destination = root / "worker"
    copy_bundle(source, destination, executable_name=executable)
    target = destination / "_internal" / "python313.dll"
    if target.read_bytes() != data:
        raise ValueError("runtime copy mismatch")
    target.unlink()
    with target.open("xb") as stream:
        stream.write(modified)
    verify_copy_identity(source, destination, (("python313.dll", target),))
    if original.read_bytes() != data:
        raise ValueError("original runtime changed")
    return destination


def host_backend_controls(bundle: Path) -> bool:
    """Prove the same bounded provider and Guardian requests outside LPAC first."""
    from omnix.process_identity import current_windows_creation_time, duplicate_parent_watch_handle
    if __package__:
        from .run_lpac_minimal_worker_probe import response_category
    else:
        from run_lpac_minimal_worker_probe import response_category
    import hashlib
    import json

    executable = bundle / "omnix-backend.exe"
    source = 'password = "synthetic-placeholder"\n'
    guardian = json.dumps({"version": 1, "kind": "python_secret_candidates", "source": source}).encode() + b"\n"
    expected = {"version": 1, "sha256": hashlib.sha256(source.encode()).hexdigest(), "line_count": 1, "lines": [1]}
    results = []
    for kind in ("guardian", "provider"):
        try:
            argument = "--guardian-secret-worker" if kind == "guardian" else "--provider-worker"
            with subprocess.Popen([str(executable), argument], env=_host_environment(), stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
                try:
                    if kind == "guardian":
                        request, response = guardian, expected
                    else:
                        handle = duplicate_parent_watch_handle(process._handle)
                        body, response = _probe_request("parent-valid", handle, os.getpid(), current_windows_creation_time())
                        request = json.dumps(body, separators=(",", ":")).encode() + b"\n"
                    output, error = process.communicate(request, timeout=30)
                    valid = (process.returncode == (0 if kind == "guardian" else 1) and len(error) <= 4096
                             and response_category(output, response) == "expected")
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.wait(timeout=10)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            valid = False
        results.append(valid)
        print(f"Surgical backend host control: kind={kind} result={'passed' if valid else 'failed'}", flush=True)
    return all(results)


def check_manifest_variants(root: Path) -> bool:
    """Compare actual packaged workers with fixed, minimal manifest changes."""
    sources = ((Path("dist/omnix-backend").absolute(), "omnix-backend.exe"),
               (Path("desktop/src-tauri/binaries/isolated-worker").absolute(), "omnix-isolated-worker.exe"))
    results = []
    for label in ("no-settings", "minimal"):
        for source, executable in sources:
            kind = "backend" if executable == "omnix-backend.exe" else "isolated"
            try:
                with tempfile.TemporaryDirectory(prefix="omnix-manifest-variant-", dir=root) as folder:
                    candidate = prepare_manifest_variant(source, Path(folder), label, executable)
                    if kind == "backend":
                        host_ok = host_backend_controls(candidate)
                        results.append(host_ok)
                        for operation, check in (
                            ("provider", lambda: _check_packaged_case(candidate, "parent-valid", immutable_runtime=True)),
                            ("guardian", lambda: check_guardian_worker(candidate, immutable_runtime=True)),
                        ):
                            try:
                                check()
                            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                                passed = False
                            else:
                                passed = True
                            results.append(passed)
                            print(f"Surgical variant: image={kind} variant={label} kind={operation} result={'passed' if passed else 'failed'}", flush=True)
                    else:
                        passed = check_candidate(candidate, packaged=True, winsock_diagnostic=False)
                        results.append(passed)
                        print(f"Surgical variant: image={kind} variant={label} result={'passed' if passed else 'failed'}", flush=True)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                results.append(False)
                print(f"Surgical variant: image={kind} variant={label} result=unavailable", flush=True)
    return all(results)


def run_control(label, operation):
    """Keep independent diagnostic controls running while preserving failures."""
    try:
        result = operation()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        result = False
    passed = result is True or result is None
    print(f"Surgical control: kind={label} result={'passed' if passed else 'failed'}", flush=True)
    return passed


def main(*, socket_only: bool = False):
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_SURGICAL_DIAGNOSTIC") != "1"):
        raise SystemExit("hosted diagnostic required")
    root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    os.environ["OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"] = "1"
    if socket_only:
        with tempfile.TemporaryDirectory(prefix="omnix-surgical-socket-", dir=root) as folder:
            passed = run_control("backend_with_socket_manifest_removed", lambda: check_socket_backend(
                Path("dist/omnix-backend").absolute(), Path(folder)))
        if not passed:
            raise SystemExit("surgical LPAC socket control failed")
        return
    source = Path("desktop/src-tauri/binaries/isolated-worker").absolute()
    results = []
    credential_ok = False
    for label, prepare in (("python", prepare_copy), ("python_and_ctypes", prepare_ctypes_copy)):
        with tempfile.TemporaryDirectory(prefix="omnix-surgical-manifest-", dir=root) as folder:
            try:
                candidate = prepare(source, Path(folder))
            except (OSError, ValueError, RuntimeError):
                results.append(False)
                print(f"Surgical LPAC diagnostic: variant={label} setup=failed", flush=True)
                continue
            print(f"Surgical LPAC diagnostic: variant={label} disposable identity verified; signature invalidated")
            # Winsock has its own hosted-only experiment and requires a different
            # opt-in. Keep this comparison limited to the actual worker protocol
            # and the unchanged native filesystem/process control.
            results.append(run_control(label + "_protocol", lambda: check_candidate(candidate, packaged=True, winsock_diagnostic=False)))
            results.append(run_control(label + "_rejections", lambda: check_candidate_rejections(candidate)))
            if label == "python_and_ctypes":
                credential_ok = run_control("synthetic_credentials", lambda: check_actual_worker_credentials(candidate))
    with tempfile.TemporaryDirectory(prefix="omnix-surgical-backend-", dir=root) as folder:
        backend_ok = run_control("backend", lambda: check_full_backend(Path("dist/omnix-backend").absolute(), Path(folder)))
    variants_ok = run_control("manifest_variants", lambda: check_manifest_variants(root))
    if not all(results) or not backend_ok or not credential_ok or not variants_ok:
        raise SystemExit("surgical LPAC worker controls failed")


if __name__ == "__main__":
    try:
        if sys.argv[1:] not in ([], ["--socket-only"]):
            raise SystemExit("unsupported diagnostic selection")
        main(socket_only=sys.argv[1:] == ["--socket-only"])
    except (OSError, ValueError, RuntimeError):
        raise SystemExit("surgical LPAC diagnostic unavailable") from None
