"""Hosted-only fixed _ctypes loader comparison on an owned disposable bundle.

The transformed copy has an invalidated PE signature. It is never used as a
product runtime or distributed. No Python initialiser is called by the fixture.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import uuid

try:
    from .cleanup_lpac_cpython_experiment import _checked, _root_in_temp
    from .check_lpac_extension_load import LpacWorker, PRELOAD_CODES
    from .check_lpac_socket_manifest import _read_image
    from .lpac_loader_images import without_manifest_resource
except ImportError:
    from cleanup_lpac_cpython_experiment import _checked, _root_in_temp
    from check_lpac_extension_load import LpacWorker, PRELOAD_CODES
    from check_lpac_socket_manifest import _read_image
    from lpac_loader_images import without_manifest_resource


def prepare_ctypes_controls(bundle: Path, environment: dict[str, str]) -> bool:
    """Create two fixed images only after verifying the independently copied source."""
    if (environment.get("GITHUB_ACTIONS") != "true" or environment.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or environment.get("OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC") != "1"
            or environment.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC") != "1"
            or not environment.get("RUNNER_TEMP") or bundle.name != "manifest-bundle"):
        raise ValueError("hosted disposable bundle required")
    root = bundle.parent
    identity = root.name.removeprefix("omnix-cpython-experiment-")
    _root_in_temp(root, Path(environment["RUNNER_TEMP"]), identity)
    marker = root / ".omnix-owned-experiment"
    original, internal = root / "bundle" / "_internal", bundle / "_internal"
    for directory in (root, original.parent, original, bundle, internal):
        _checked(directory)
        if directory.resolve(strict=True) != directory:
            raise ValueError("redirected diagnostic bundle")
    _checked(marker)
    with marker.open("rb") as stream:
        if stream.read(33) != identity.encode("ascii"):
            raise ValueError("invalid diagnostic ownership marker")
    for path in (original / "_ctypes.pyd", internal / "_ctypes.pyd"):
        _checked(path)
    data = _read_image(original / "_ctypes.pyd")
    if _read_image(internal / "_ctypes.pyd") != data:
        raise ValueError("unexpected diagnostic extension")
    changed = without_manifest_resource(data)
    if changed == data:
        return False
    for name, content in (("omnix-lpac-ctypes-control.pyd", data),
                          ("omnix-lpac-ctypes-no-manifest.pyd", changed)):
        target = internal / name
        with target.open("xb") as output:
            output.write(content)
        _checked(target)
        if _read_image(target) != content:
            raise ValueError("diagnostic extension verification failed")
    if _read_image(original / "_ctypes.pyd") != data or _read_image(internal / "_ctypes.pyd") != data:
        raise ValueError("diagnostic source changed")
    return True


def check_ctypes_manifest(bundle: Path, environment: dict[str, str], rustc: str, system_root: str) -> bool:
    """Compare fixed copies with host controls, preserving the existing LPAC policy."""
    if LpacWorker is None or not prepare_ctypes_controls(bundle, environment):
        print("LPAC ctypes manifest: unavailable")
        return False
    fixture = bundle / ("omnix-lpac-ctypes-" + uuid.uuid4().hex + ".exe")
    symbols = fixture.with_suffix(".pdb")
    if fixture.exists() or symbols.exists():
        return False
    env = {"SystemRoot": system_root, "WINDIR": system_root, "PATH": str(Path(system_root) / "System32")}
    try:
        compiled = subprocess.run([rustc, "-O", "--edition=2021", str(Path(__file__).with_name("windows_isolation_fixture.rs")),
                                   "-o", str(fixture)], capture_output=True, timeout=60, check=False)
        if compiled.returncode != 0:
            return False
        for variant in ("control", "removed"):
            args = ("runtime-load-ctypes-manifest-control", variant)
            host = subprocess.run([str(fixture), *args], env=env, capture_output=True, timeout=15, check=False)
            if host.returncode != 0:
                print("LPAC ctypes manifest: host control unavailable")
                return False
            with LpacWorker(fixture, args, stage_bundle=True, immutable_runtime=True) as worker:
                code = worker.wait(15_000)
            if code not in PRELOAD_CODES:
                print("LPAC ctypes manifest: worker observation unavailable")
                return False
            print(f"LPAC ctypes manifest: variant={variant} host=loaded lpac={PRELOAD_CODES[code]}")
        return True
    finally:
        for path in (fixture, symbols):
            path.unlink(missing_ok=True)
