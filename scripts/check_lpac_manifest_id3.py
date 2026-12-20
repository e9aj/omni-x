"""Hosted-only comparison of source-built CPython DLL manifest resource ID 3.

The source-built images are unsigned and confined to the disposable experiment.
No production runtime, executable manifest or isolation policy is changed.
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess

STAGE = "setup"

try:
    from .check_lpac_experimental_core import digest, host_load_control, make_experimental_copy
    from .check_lpac_python_pe import inspect_python_pe
    from .run_lpac_socket_dependencies import check_host_and_protected_workers
    from .cleanup_lpac_cpython_experiment import _checked
except ImportError:
    from check_lpac_experimental_core import digest, host_load_control, make_experimental_copy
    from check_lpac_python_pe import inspect_python_pe
    from run_lpac_socket_dependencies import check_host_and_protected_workers
    from cleanup_lpac_cpython_experiment import _checked


def validate_image(path: Path, manifest_hash: str, required_exports: set[str]) -> None:
    """Require the exact source manifest at ID 3 and an x64 DLL with its exports."""
    image = inspect_python_pe(path, include_exports=True, include_manifest_details=True)
    resources = image["manifest_resources"]
    if (image["machine"] != 0x8664 or not image["pe32_plus"] or not image["dll"]
            or not required_exports.issubset(image["exports"]) or image["external_manifest_present"]
            or not resources or any(item != (3, manifest_hash) for item in resources)):
        raise ValueError("source-built image manifest or ABI is unverified")


def install_extension(destination: Path, original: Path, built: Path) -> None:
    """Replace one verified fixed file in the new disposable copy only."""
    target = destination / "_internal" / original.name
    if original.name not in {"_socket.pyd", "_ctypes.pyd"}:
        raise ValueError("unexpected extension")
    for path in (destination, target.parent, target, original, built):
        _checked(path)
        if path.resolve(strict=True) != path.absolute():
            raise ValueError("redirected experimental extension")
    if target.samefile(original) or target.samefile(built):
        raise ValueError("experimental extension must be a separate copy")
    if not 0 < built.stat().st_size <= 64 * 1024 * 1024:
        raise ValueError("experimental extension exceeds its limit")
    before, after = digest(original), digest(built)
    if digest(target) != before or before == after:
        raise ValueError("unexpected experimental extension")
    target.unlink()
    with built.open("rb") as source, target.open("xb") as output:
        shutil.copyfileobj(source, output)
    if digest(target) != after or digest(original) != before:
        raise ValueError("experimental extension integrity failed")


def main() -> None:
    global STAGE
    parser = argparse.ArgumentParser()
    for name in ("bundle", "core", "socket", "ctypes", "manifest", "destination"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_CPYTHON_EXPERIMENT") != "1"
            or os.environ.get("OMNIX_LPAC_MANIFEST_ID3") != "1"):
        raise SystemExit("hosted manifest experiment required")
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    for path in (args.core, args.socket, args.ctypes, args.manifest, args.destination):
        if not path.resolve().is_relative_to(temp) or path.resolve() == temp:
            raise SystemExit("experiment files must be inside runner temporary storage")
    for path in (args.core, args.socket, args.ctypes, args.manifest):
        _checked(path)
    if not 0 < args.manifest.stat().st_size <= 1024 * 1024:
        raise ValueError("invalid source manifest")
    STAGE = "image_validation"
    manifest_hash = digest(args.manifest)
    for path, exports in ((args.core, {"Py_Initialize", "Py_GetVersion", "Py_FinalizeEx", "PyImport_ImportModule"}),
                          (args.socket, {"PyInit__socket"}), (args.ctypes, {"PyInit__ctypes"})):
        validate_image(path, manifest_hash, exports)
    print("Experimental manifest ID 3: core, socket and ctypes resources and exports verified")
    STAGE = "disposable_copy"
    make_experimental_copy(args.bundle, args.core, args.destination)
    for name, path in (("_socket.pyd", args.socket), ("_ctypes.pyd", args.ctypes)):
        install_extension(args.destination, args.bundle / "_internal" / name, path)
    STAGE = "core_host_control"
    host_load_control(args.destination / "_internal" / "python313.dll")
    STAGE = "worker_controls_and_boundaries"
    env = dict(os.environ, OMNIX_LPAC_ONEDIR=str(args.destination), OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC="1")
    env.pop("OMNIX_LPAC_TRACE_ACTIVE", None)
    if not check_host_and_protected_workers(args.destination, env, "manifest-id3", collect_matrix_on_failure=True):
        raise SystemExit("experimental actual worker checks failed")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        print(f"Experimental manifest ID 3: result=failed stage={STAGE}")
        raise SystemExit(1) from None
