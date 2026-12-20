"""Hosted-only diagnostic of the actual narrow worker with a disposable PE copy.

Only the Python DLL's manifest resource index changes. The modified image is
never shipped or used by the product. Its signature is no longer valid.
"""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

if __package__:
    from .check_lpac_candidate_boundaries import check_candidate_rejections, verify_copy_identity
    from .check_lpac_actual_worker_credentials import check_actual_worker_credentials
    from .check_packaged_lpac_guardian import check_guardian_worker
    from .check_packaged_lpac_worker import _check_packaged_case
    from .lpac_loader_images import without_manifest_resource
    from .run_lpac_minimal_worker_probe import check_candidate
    from .run_lpac_socket_dependencies import copy_bundle
    from .verify_packaged_isolated_worker import verify_archive
else:
    from check_lpac_candidate_boundaries import check_candidate_rejections, verify_copy_identity
    from check_lpac_actual_worker_credentials import check_actual_worker_credentials
    from check_packaged_lpac_guardian import check_guardian_worker
    from check_packaged_lpac_worker import _check_packaged_case
    from lpac_loader_images import without_manifest_resource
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
    """Exercise the exact packaged provider and Guardian with synthetic requests."""
    candidate = prepare_ctypes_copy(source, root, executable_name="omnix-backend.exe")
    results = []
    for label, check in (("provider", lambda: _check_packaged_case(candidate, "parent-valid", immutable_runtime=True)),
                         ("guardian", lambda: check_guardian_worker(candidate, immutable_runtime=True))):
        try:
            check()
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            results.append(False)
            print(f"Surgical packaged backend: kind={label} result=failed")
        else:
            results.append(True)
            print(f"Surgical packaged backend: kind={label} result=passed")
    return all(results)


def main():
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_SURGICAL_DIAGNOSTIC") != "1"):
        raise SystemExit("hosted diagnostic required")
    root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    source = Path("desktop/src-tauri/binaries/isolated-worker").absolute()
    results = []
    for label, prepare in (("python", prepare_copy), ("python_and_ctypes", prepare_ctypes_copy)):
        with tempfile.TemporaryDirectory(prefix="omnix-surgical-manifest-", dir=root) as folder:
            candidate = prepare(source, Path(folder))
            print(f"Surgical LPAC diagnostic: variant={label} disposable identity verified; signature invalidated")
            # Winsock has its own hosted-only experiment and requires a different
            # opt-in. Keep this comparison limited to the actual worker protocol
            # and the unchanged native filesystem/process control.
            valid = check_candidate(candidate, packaged=True, winsock_diagnostic=False)
            check_candidate_rejections(candidate)
            results.append(valid)
            print(f"Surgical LPAC protocol: variant={label} result={'passed' if valid else 'failed'}; production gate unchanged")
            if label == "python_and_ctypes":
                credential_ok = check_actual_worker_credentials(candidate)
    with tempfile.TemporaryDirectory(prefix="omnix-surgical-backend-", dir=root) as folder:
        backend_ok = check_full_backend(Path("dist/omnix-backend").absolute(), Path(folder))
    if not results[-1] or not backend_ok or not credential_ok:
        raise SystemExit("surgical LPAC worker controls failed")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError):
        raise SystemExit("surgical LPAC diagnostic unavailable") from None
