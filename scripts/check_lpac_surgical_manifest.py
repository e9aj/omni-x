"""Hosted-only diagnostic of the actual narrow worker with a disposable PE copy.

Only the Python DLL's manifest resource index changes. The modified image is
never shipped or used by the product. Its signature is no longer valid.
"""
import hashlib
import os
from pathlib import Path
import tempfile

if __package__:
    from .check_lpac_candidate_boundaries import check_candidate_rejections, verify_copy_identity
    from .lpac_loader_images import without_manifest_resource
    from .run_lpac_minimal_worker_probe import check_candidate
    from .run_lpac_socket_dependencies import copy_bundle
    from .verify_packaged_isolated_worker import verify_archive
else:
    from check_lpac_candidate_boundaries import check_candidate_rejections, verify_copy_identity
    from lpac_loader_images import without_manifest_resource
    from run_lpac_minimal_worker_probe import check_candidate
    from run_lpac_socket_dependencies import copy_bundle
    from verify_packaged_isolated_worker import verify_archive


def prepare_copy(source: Path, root: Path) -> Path:
    """Create a new disposable copy and verify its only changed file."""
    original = source / "_internal" / "python313.dll"
    if not 0 < original.stat().st_size <= 64 * 1024 * 1024:
        raise ValueError("invalid runtime size")
    original_bytes = original.read_bytes()
    modified = without_manifest_resource(original_bytes)
    if hashlib.sha256(original_bytes).digest() == hashlib.sha256(modified).digest():
        raise ValueError("manifest copy was unchanged")
    destination = root / "isolated-worker"
    copy_bundle(source, destination, executable_name="omnix-isolated-worker.exe")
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
    verify_archive(destination / "omnix-isolated-worker.exe")
    return destination


def main():
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_SURGICAL_DIAGNOSTIC") != "1"):
        raise SystemExit("hosted diagnostic required")
    root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    source = Path("desktop/src-tauri/binaries/isolated-worker").absolute()
    with tempfile.TemporaryDirectory(prefix="omnix-surgical-manifest-", dir=root) as folder:
        candidate = prepare_copy(source, Path(folder))
        print("Surgical LPAC diagnostic: disposable image identity verified; signature invalidated")
        valid = check_candidate(candidate, packaged=True, winsock_diagnostic=True)
        check_candidate_rejections(candidate)
        if not valid:
            raise SystemExit("surgical LPAC worker controls failed")
        print("Surgical LPAC worker protocol controls: passed; production gate unchanged")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError):
        raise SystemExit("surgical LPAC diagnostic unavailable") from None
