"""Hosted-only comparison of source-built DLLs without manifest resources.

The executable and all original bundles remain unchanged. These unsigned source
builds are diagnostic inputs only and must never be shipped as product files.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

try:
    from .check_lpac_credential_manager import check_credential_manager_candidate
    from .check_lpac_experimental_core import digest, host_load_control
    from .check_lpac_candidate_boundaries import (check_candidate_rejections, check_instrumented_candidate,
                                                report_boundary_failure, verify_copy_identity)
    from .check_lpac_packaged_backend_candidate import check_packaged_backend
    from .check_lpac_signed_candidate import check_signed_candidate
    from .check_lpac_python_pe import inspect_python_pe
    from .cleanup_lpac_cpython_experiment import _checked
    from .run_lpac_socket_dependencies import copy_bundle, check_host_and_protected_workers
    from .run_lpac_minimal_worker_probe import check_candidate
    from .verify_packaged_isolated_worker import verify_archive
    from .lpac_loader_images import _manifest_payload
except ImportError:
    from check_lpac_credential_manager import check_credential_manager_candidate
    from check_lpac_experimental_core import digest, host_load_control
    from check_lpac_candidate_boundaries import (check_candidate_rejections, check_instrumented_candidate,
                                               report_boundary_failure, verify_copy_identity)
    from check_lpac_packaged_backend_candidate import check_packaged_backend
    from check_lpac_signed_candidate import check_signed_candidate
    from check_lpac_python_pe import inspect_python_pe
    from cleanup_lpac_cpython_experiment import _checked
    from run_lpac_socket_dependencies import copy_bundle, check_host_and_protected_workers
    from run_lpac_minimal_worker_probe import check_candidate
    from verify_packaged_isolated_worker import verify_archive
    from lpac_loader_images import _manifest_payload


_STAGES = frozenset({"copy_backend", "copy_isolated", "copy_boundary", "replace_backend",
                     "replace_isolated", "replace_boundary", "verify_backend", "verify_isolated",
                     "verify_boundary", "verify_archive", "host_control"})


def run_stage(stage, operation):
    """Report fixed setup categories without printing paths or native messages."""
    if stage not in _STAGES:
        raise ValueError("unknown diagnostic stage")
    try:
        return operation()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        known = {"build exceeds bounds": "bounds",
                 "invalid build directory": "directory",
                 "redirected or unsupported experiment entry": "redirected",
                 "redirected or unsupported bundle entry": "redirected",
                 "build changed during copy": "identity",
                 "build copy verification failed": "identity",
                 "candidate bundle identity mismatch": "identity",
                 "diagnostic image integrity failed": "identity",
                 "worker base library exceeds entry limit": "bounds",
                 "bundle directory limit exceeded": "bounds",
                 "bundle entry limit exceeded": "bounds",
                 "bundle size limit exceeded": "bounds"}
        category = ("os_error" if isinstance(error, OSError) else
                    known.get(str(error), "invalid") if isinstance(error, ValueError) else "runtime")
        code = getattr(error, "winerror", None)
        code = code if type(code) is int and 0 <= code <= 65535 else 0
        print(f"LPAC candidate setup: stage={stage} result=failed category={category} code={code}", flush=True)
        raise


REQUIRED = {
    "python313.dll": {"Py_Initialize", "Py_GetVersion", "Py_FinalizeEx", "PyImport_ImportModule"},
    "_socket.pyd": {"PyInit__socket"},
    "_ctypes.pyd": {"PyInit__ctypes"},
}


def validate_image(path: Path, name: str, manifest: Path | None = None) -> None:
    """Require the expected x64 DLL and exact selected manifest policy."""
    if name not in REQUIRED:
        raise ValueError("unexpected image")
    _checked(path)
    if not 0 < path.stat().st_size <= 64 * 1024 * 1024:
        raise ValueError("invalid image size")
    image = inspect_python_pe(path, include_exports=True)
    if (image["machine"] != 0x8664 or not image["pe32_plus"] or not image["dll"]
            or not REQUIRED[name].issubset(image["exports"]) or image["embedded_manifest_present"] != bool(manifest)
            or image["external_manifest_present"]):
        raise ValueError("source-built image is unverified")
    if manifest is not None:
        _checked(manifest)
        if not 1 <= manifest.stat().st_size <= 65536:
            raise ValueError("invalid source manifest")
        def canonical(data: bytes) -> str:
            if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
                raise ValueError("invalid source manifest")
            return ET.canonicalize(data.decode("utf-8-sig"), strip_text=True, rewrite_prefixes=True)
        if canonical(_manifest_payload(path.read_bytes())[1]) != canonical(manifest.read_bytes()):
            raise ValueError("source-built manifest differs from the reviewed source")


def replace_copy(bundle: Path, original: Path, built: Path, name: str, manifest: Path | None = None) -> None:
    """Replace only a verified file in the disposable copy, preserving the original."""
    validate_image(built, name, manifest)
    target = bundle / "_internal" / name
    for path in (bundle, target.parent, target, original, built):
        _checked(path)
        if path.resolve(strict=True) != path.absolute():
            raise ValueError("redirected diagnostic image")
    if target.samefile(original) or target.samefile(built):
        raise ValueError("diagnostic image must be a separate copy")
    before, after = digest(original), digest(built)
    if digest(target) != before or before == after:
        raise ValueError("unexpected diagnostic image")
    target.unlink()
    with built.open("rb") as source, target.open("xb") as output:
        shutil.copyfileobj(source, output)
    if digest(target) != after or digest(original) != before:
        raise ValueError("diagnostic image integrity failed")


def main() -> None:
    parser = argparse.ArgumentParser()
    for name in ("bundle", "core", "socket", "ctypes", "destination", "boundary-bundle"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_CPYTHON_EXPERIMENT") != "1"
            or (os.environ.get("OMNIX_LPAC_NO_DLL_MANIFEST") == "1") == (os.environ.get("OMNIX_LPAC_COMMON_CONTROLS_EXPERIMENT") == "1")
            or bool(args.manifest) != (os.environ.get("OMNIX_LPAC_COMMON_CONTROLS_EXPERIMENT") == "1")
            or os.environ.get("OMNIX_LPAC_MANIFEST_ID3") == "1"):
        raise SystemExit("hosted no-manifest experiment required")
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    for path in (args.core, args.socket, args.ctypes, args.destination, args.boundary_bundle, *([args.manifest] if args.manifest else [])):
        if not path.resolve().is_relative_to(temp) or path.resolve() == temp:
            raise SystemExit("experiment files must be inside runner temporary storage")
    images = (("python313.dll", args.core), ("_socket.pyd", args.socket), ("_ctypes.pyd", args.ctypes))
    for name, path in images:
        validate_image(path, name, args.manifest)
    print("Experimental DLL images: resources and exports verified")
    isolated = Path("desktop/src-tauri/binaries/isolated-worker").absolute()
    copies = ((args.bundle, args.destination, "omnix-backend.exe"),
              (isolated, args.destination.with_name("isolated-worker"), "omnix-isolated-worker.exe"))
    for original, destination, executable in copies:
        kind = "backend" if executable == "omnix-backend.exe" else "isolated"
        if destination.exists() or destination.resolve().parent != args.destination.resolve().parent:
            raise ValueError("unexpected diagnostic destination")
        run_stage("copy_" + kind, lambda: copy_bundle(original.absolute(), destination.absolute(), executable_name=executable))
        for name, built in images:
            if executable == "omnix-isolated-worker.exe" and name != "python313.dll" and not (original / "_internal" / name).exists():
                # A narrow worker may omit an extension entirely. Do not add it.
                if (destination / "_internal" / name).exists():
                    raise ValueError("unexpected diagnostic extension")
                continue
            run_stage("replace_" + kind, lambda: replace_copy(destination, original / "_internal" / name, built, name, args.manifest))
        if digest(destination / executable) != digest(original / executable):
            raise ValueError("executable manifest or image changed")
        selected = tuple((name, built) for name, built in images
                         if (original / "_internal" / name).exists())
        run_stage("verify_" + kind, lambda: verify_copy_identity(original, destination, selected))
    # The separately built probe is never part of the product image. Its only
    # purpose is to exercise the narrow worker imports and fixed synthetic
    # operations under the same LPAC policy.
    run_stage("verify_archive", lambda: verify_archive(args.boundary_bundle / "omnix-backend.exe"))
    boundary = args.destination.with_name("boundary-worker")
    run_stage("copy_boundary", lambda: copy_bundle(args.boundary_bundle.absolute(), boundary.absolute()))
    for name, built in images:
        run_stage("replace_boundary", lambda: replace_copy(boundary, args.boundary_bundle / "_internal" / name, built, name, args.manifest))
    run_stage("verify_boundary", lambda: verify_copy_identity(args.boundary_bundle, boundary, images))
    run_stage("verify_archive", lambda: verify_archive(boundary / "omnix-backend.exe"))
    print("Candidate runtime bundle identities: verified")
    isolated_copy = copies[1][1]
    run_stage("verify_archive", lambda: verify_archive(isolated_copy / "omnix-isolated-worker.exe"))
    run_stage("host_control", lambda: host_load_control(args.destination / "_internal" / "python313.dll"))
    # This checks only a new session-scoped synthetic marker against the
    # suspended candidate tokens. It cannot establish in-process vault access.
    try:
        credential_manager_ok = check_credential_manager_candidate(isolated_copy)
    except Exception:
        # The hosted diagnostic must never emit native exception text or paths.
        credential_manager_ok = False
    print(f"Hosted synthetic Credential Manager impersonation: result={'passed' if credential_manager_ok else 'unavailable_or_failed'}")
    env = dict(os.environ, OMNIX_LPAC_ONEDIR=str(args.destination), OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC="1")
    env.pop("OMNIX_LPAC_TRACE_ACTIVE", None)
    # Run both even when the legacy full-backend controls fail.
    try:
        legacy = check_host_and_protected_workers(args.destination, env, "no-dll-manifest", collect_matrix_on_failure=True)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        print("Experimental no-DLL-manifest legacy controls: unavailable")
        legacy = False
    previous = os.environ.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC")
    try:
        os.environ["OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"] = "1"
        backend_ok = check_packaged_backend(args.destination)
        signed_ok = check_signed_candidate(isolated_copy)
        isolated_ok = True
        for stage, check in (
            ("candidate", lambda: check_candidate(isolated_copy, packaged=True, winsock_diagnostic=True)),
            ("rejections", lambda: check_candidate_rejections(isolated_copy)),
            ("instrumented", lambda: check_instrumented_candidate(boundary)),
        ):
            try:
                if check() is False:
                    isolated_ok = False
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                report_boundary_failure(stage, error)
                isolated_ok = False
    finally:
        if previous is None:
            os.environ.pop("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC", None)
        else:
            os.environ["OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"] = previous
    print(f"Experimental no-DLL-manifest workers: legacy={'passed' if legacy else 'failed'} "
          f"isolated={'passed' if isolated_ok else 'failed'}")
    if not credential_manager_ok or not signed_ok or not backend_ok or not legacy or not isolated_ok:
        raise SystemExit("experimental actual worker checks failed")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        print("Experimental no-DLL-manifest comparison: unavailable")
        raise SystemExit(1) from None
