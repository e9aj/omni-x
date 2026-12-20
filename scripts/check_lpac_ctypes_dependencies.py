"""Hosted-only fixed direct-import observations for the packaged _ctypes image.

These independent loads do not establish that the actual worker can load.
Unknown imports are counted, never passed to the native fixture or printed.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import uuid

try:
    from .cleanup_lpac_cpython_experiment import _checked, _root_in_temp
    from .check_lpac_extension_load import LpacWorker, LOAD_CODES
    from .check_lpac_python_pe import inspect_python_pe
    from .check_lpac_socket_dependencies import DEPENDENCIES, STAGED_CODES
except ImportError:
    from cleanup_lpac_cpython_experiment import _checked, _root_in_temp
    from check_lpac_extension_load import LpacWorker, LOAD_CODES
    from check_lpac_python_pe import inspect_python_pe
    from check_lpac_socket_dependencies import DEPENDENCIES, STAGED_CODES

_NAMES = DEPENDENCIES | {"libffi-8.dll"}
_MAX_PROBES = 8
_STAGED = {"libffi-8.dll", "python313.dll", "vcruntime140.dll", "vcruntime140_1.dll"}


def select_ctypes_dependencies(imports: list[str]) -> tuple[list[str], int]:
    """Select fixed names only, prioritising packaged runtime dependencies."""
    if (not isinstance(imports, list) or len(imports) > 128
            or any(not isinstance(name, str) or name != name.casefold() for name in imports)):
        raise ValueError("invalid import metadata")
    names = set(imports)
    selected = sorted(names & _NAMES, key=lambda name: (name not in _STAGED, name))[:_MAX_PROBES]
    return selected, len(names) - len(selected)


def check_ctypes_dependencies(bundle: Path, environment: dict[str, str], rustc: str, system_root: str) -> list[str]:
    """Use the existing immutable LPAC policy on owned hosted copies only."""
    if (LpacWorker is None or environment.get("GITHUB_ACTIONS") != "true"
            or environment.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or environment.get("OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC") != "1"
            or environment.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC") != "1"
            or not environment.get("RUNNER_TEMP") or bundle.name != "manifest-bundle"):
        raise ValueError("hosted disposable bundle required")
    root = bundle.parent
    identity = root.name.removeprefix("omnix-cpython-experiment-")
    _root_in_temp(root, Path(environment["RUNNER_TEMP"]), identity)
    internal = bundle / "_internal"
    for path in (root, bundle, internal, root / ".omnix-owned-experiment", internal / "_ctypes.pyd"):
        _checked(path)
        if path.resolve(strict=True) != path:
            raise ValueError("redirected diagnostic bundle")
    with (root / ".omnix-owned-experiment").open("rb") as marker:
        if marker.read(33) != identity.encode("ascii"):
            raise ValueError("invalid diagnostic ownership marker")
    imports = inspect_python_pe(internal / "_ctypes.pyd", include_imports=True)["imports"]
    selected, unprobed = select_ctypes_dependencies(imports)
    executable = bundle / ("omnix-lpac-ctypes-deps-" + uuid.uuid4().hex + ".exe")
    symbols = executable.with_suffix(".pdb")
    if executable.exists() or symbols.exists():
        raise ValueError("fixture already exists")
    lines = []
    try:
        source = Path(__file__).with_name("windows_isolation_fixture.rs")
        compiled = subprocess.run([rustc, "-O", "--edition=2021", str(source), "-o", str(executable)],
                                  capture_output=True, timeout=60, check=False)
        if compiled.returncode != 0:
            raise ValueError("fixture compilation failed")
        env = {"LOCALAPPDATA": str(bundle), "SystemRoot": system_root, "WINDIR": system_root,
               "PATH": str(Path(system_root) / "System32")}
        for name in selected:
            args = ("runtime-load-staged-dependency" if name in _STAGED else
                    "runtime-load-socket-dependency", name)
            codes = STAGED_CODES if name in _STAGED else LOAD_CODES
            host = subprocess.run([str(executable), *args], env=env, capture_output=True, timeout=15, check=False)
            if host.returncode not in codes:
                raise ValueError("host dependency control unavailable")
            lpac = "not_run"
            if host.returncode == 0:
                with LpacWorker(executable, args, stage_bundle=True, immutable_runtime=True) as worker:
                    code = worker.wait(15_000)
                if code not in codes:
                    raise ValueError("dependency observation unavailable")
                lpac = codes[code]
            lines.append(f"LPAC ctypes dependency: name={name} host={codes[host.returncode]} lpac={lpac}")
        lines.append(f"LPAC ctypes dependency unprobed count={unprobed}")
        return lines
    finally:
        for path in (executable, symbols):
            path.unlink(missing_ok=True)
