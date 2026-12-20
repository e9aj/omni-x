"""Hosted-only differential for a disposable socket extension copy.

Never invokes PyInit or changes the product bundle. Modified PE signatures are
invalid and these images must never be distributed or used as product runtimes.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import uuid

try:
    from .cleanup_lpac_cpython_experiment import _checked, _root_in_temp
    from .check_lpac_extension_load import LpacWorker, PRELOAD_CODES, LOAD_CODES
    from .check_lpac_python_pe import inspect_python_pe
    from .lpac_loader_images import without_manifest_resource
except ImportError:
    from cleanup_lpac_cpython_experiment import _checked, _root_in_temp
    from check_lpac_extension_load import LpacWorker, PRELOAD_CODES, LOAD_CODES
    from check_lpac_python_pe import inspect_python_pe
    from lpac_loader_images import without_manifest_resource

_LIMIT = 64 * 1024 * 1024
_CORE_DEPENDENCIES = ("vcruntime140.dll", "vcruntime140_1.dll")


def prepare_dependency_comparison(bundle: Path, environment: dict[str, str]) -> tuple[str, ...]:
    """Change only fixed native images in the already verified hosted copy.

    This second observation retains the original bundle and the first comparison
    as controls. Modified image signatures are invalid and must never ship.
    """
    if (environment.get("GITHUB_ACTIONS") != "true" or environment.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or environment.get("OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC") != "1" or not environment.get("RUNNER_TEMP")
            or bundle.name != "manifest-bundle"):
        raise ValueError("hosted disposable bundle required")
    root = bundle.parent
    identity = root.name.removeprefix("omnix-cpython-experiment-")
    _root_in_temp(root, Path(environment["RUNNER_TEMP"]), identity)
    marker = root / ".omnix-owned-experiment"
    original, internal = root / "bundle" / "_internal", bundle / "_internal"
    for directory in (root, bundle, internal, original.parent, original):
        _checked(directory)
        if directory.resolve(strict=True) != directory:
            raise ValueError("redirected diagnostic bundle")
    _checked(marker)
    with marker.open("rb") as stream:
        if stream.read(33) != identity.encode("ascii"):
            raise ValueError("invalid diagnostic ownership marker")
    # The preceding comparison must have transformed exactly these two files.
    for name in ("python313.dll", "_socket.pyd"):
        _checked(original / name)
        _checked(internal / name)
        if _read_image(internal / name) != without_manifest_resource(_read_image(original / name)):
            raise ValueError("unexpected diagnostic image")
    changes = []
    for name in _CORE_DEPENDENCIES:
        source, target = original / name, internal / name
        if not source.exists() and not target.exists():
            continue
        _checked(source)
        _checked(target)
        data = _read_image(source)
        if _read_image(target) != data:
            raise ValueError("unexpected diagnostic dependency")
        if inspect_python_pe(source)["embedded_manifest_present"]:
            changed = without_manifest_resource(data)
            if changed == data:
                raise ValueError("diagnostic dependency transformation failed")
            changes.append((name, data, changed))
    # Validate every image before replacing any. Exclusive creation prevents
    # adopting an unexpected file; cleanup owns only the bounded experiment root.
    for name, data, changed in changes:
        target = internal / name
        _checked(target)
        if _read_image(target) != data:
            raise ValueError("diagnostic dependency changed")
        target.unlink()
        with target.open("xb") as output:
            output.write(changed)
        if _read_image(target) != changed or _read_image(original / name) != data:
            raise ValueError("diagnostic dependency verification failed")
    return tuple(name for name, _, _ in changes)


def _read_image(path: Path) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(_LIMIT + 1)
    if not 0 < len(data) <= _LIMIT:
        raise ValueError("diagnostic image exceeds its limit")
    return data


def prepare_worker_comparison(bundle: Path, environment: dict[str, str]) -> None:
    """Use only the owned diagnostic copy, with exact verified PE transformations.

    These images have invalidated signatures and are never product runtimes.
    The original copied bundle remains unchanged as an independent control.
    """
    if (environment.get("GITHUB_ACTIONS") != "true" or environment.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or environment.get("OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC") != "1" or not environment.get("RUNNER_TEMP")
            or bundle.name != "manifest-bundle"):
        raise ValueError("hosted disposable bundle required")
    root = bundle.parent
    identity = root.name.removeprefix("omnix-cpython-experiment-")
    _root_in_temp(root, Path(environment["RUNNER_TEMP"]), identity)
    marker = root / ".omnix-owned-experiment"
    original = root / "bundle" / "_internal"
    internal = bundle / "_internal"
    for directory in (root, bundle, internal, original.parent, original):
        _checked(directory)
        if directory.resolve(strict=True) != directory:
            raise ValueError("redirected diagnostic bundle")
    _checked(marker)
    with marker.open("rb") as stream:
        if stream.read(33) != identity.encode("ascii"):
            raise ValueError("invalid diagnostic ownership marker")
    for name in ("python313.dll", "_socket.pyd"):
        _checked(original / name)
        _checked(internal / name)
    core = _read_image(original / "python313.dll")
    socket = _read_image(original / "_socket.pyd")
    if (_read_image(internal / "python313.dll") != without_manifest_resource(core)
            or _read_image(internal / "_socket.pyd") != socket
            or _read_image(internal / "omnix-lpac-socket-control.pyd") != socket
            or _read_image(internal / "omnix-lpac-socket-no-manifest.pyd") != without_manifest_resource(socket)):
        raise ValueError("diagnostic image comparison failed")
    stripped = without_manifest_resource(socket)
    # Only the independently owned diagnostic copy is replaced.
    (internal / "_socket.pyd").unlink()
    with (internal / "_socket.pyd").open("xb") as output:
        output.write(stripped)
    if _read_image(internal / "_socket.pyd") != stripped or _read_image(original / "_socket.pyd") != socket:
        raise ValueError("diagnostic image verification failed")


def prepare_disposable_images(bundle: Path, environment: dict[str, str]) -> bool:
    """Prepare only the caller's newly copied diagnostic bundle, never the source."""
    if (environment.get("GITHUB_ACTIONS") != "true" or environment.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or environment.get("OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC") != "1" or not environment.get("RUNNER_TEMP")
            or bundle.name != "manifest-bundle"):
        raise ValueError("hosted disposable bundle required")
    root = bundle.parent
    identifier = root.name.removeprefix("omnix-cpython-experiment-")
    _root_in_temp(root, Path(environment["RUNNER_TEMP"]), identifier)
    marker = root / ".omnix-owned-experiment"
    internal = bundle / "_internal"
    for directory in (root, bundle, internal):
        _checked(directory)
        if directory.resolve(strict=True) != directory:
            raise ValueError("redirected diagnostic bundle")
    _checked(marker)
    with marker.open("rb") as stream:
        if stream.read(33) != identifier.encode("ascii"):
            raise ValueError("invalid diagnostic ownership marker")
    core, socket = internal / "python313.dll", internal / "_socket.pyd"
    _checked(core)
    _checked(socket)
    if any(not 0 < path.stat().st_size <= _LIMIT for path in (core, socket)):
        raise ValueError("diagnostic image exceeds its limit")
    if not all(inspect_python_pe(path)["embedded_manifest_present"] for path in (core, socket)):
        return False
    core_data, socket_data = _read_image(core), _read_image(socket)
    stripped_core = without_manifest_resource(core_data)
    stripped_socket = without_manifest_resource(socket_data)
    if stripped_core == core_data or stripped_socket == socket_data:
        raise ValueError("diagnostic manifest transformation failed")
    for name, data in (("omnix-lpac-socket-control.pyd", socket_data),
                       ("omnix-lpac-socket-no-manifest.pyd", stripped_socket)):
        with (internal / name).open("xb") as output:
            output.write(data)
    # This directory is an independently copied disposable bundle. Preserve the
    # original source bundle and verify the copied core before replacing it.
    if hashlib.sha256(_read_image(core)).digest() != hashlib.sha256(core_data).digest():
        raise ValueError("diagnostic core changed")
    core.unlink()
    with core.open("xb") as output:
        output.write(stripped_core)
    return True


def check_socket_manifest(bundle: Path, environment: dict[str, str]) -> bool:
    """Observe fixed host/LPAC loads of the two prepared socket images."""
    if LpacWorker is None:
        return False
    rustc = shutil.which("rustc")
    system_root = environment.get("SYSTEMROOT") or environment.get("SystemRoot")
    if not rustc or not system_root:
        return False
    if not prepare_disposable_images(bundle, environment):
        print("LPAC socket manifest: embedded manifest unavailable")
        return True
    fixture = bundle / ("omnix-lpac-socket-manifest-" + uuid.uuid4().hex + ".exe")
    symbols = fixture.with_suffix(".pdb")
    if fixture.exists() or symbols.exists():
        return False
    previous_gate = os.environ.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC")
    os.environ["OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"] = "1"
    try:
        result = subprocess.run([rustc, "-O", "--edition=2021", str(Path(__file__).with_name("windows_isolation_fixture.rs")),
                                 "-o", str(fixture)], capture_output=True, timeout=60, check=False)
        if result.returncode != 0:
            return False
        env = {"SystemRoot": system_root, "WINDIR": system_root, "PATH": str(Path(system_root) / "System32")}
        for variant in ("control", "removed"):
            args = ("runtime-load-socket-manifest-control", variant)
            host = subprocess.run([str(fixture), *args], env=env, capture_output=True, timeout=15, check=False)
            if host.returncode != 0:
                print("LPAC socket manifest: host control unavailable")
                return False
            with LpacWorker(fixture, args, stage_bundle=True, immutable_runtime=True) as worker:
                code = worker.wait(15_000)
            if code not in PRELOAD_CODES:
                return False
            print(f"LPAC socket manifest: variant={variant} host=loaded lpac={PRELOAD_CODES[code]}")
        return True  # Observations completed, not a claim of isolation.
    finally:
        if previous_gate is None:
            os.environ.pop("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC", None)
        else:
            os.environ["OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"] = previous_gate
        for path in (fixture, symbols):
            path.unlink(missing_ok=True)
