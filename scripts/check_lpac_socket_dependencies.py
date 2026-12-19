"""Hosted-only fixed-name loader comparison for packaged socket/core imports.

PE names select only hard-coded native probes. Unknown names are counted and
never loaded or printed. Each probe uses a fresh process and existing LPAC policy.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import uuid

try:
    from .check_lpac_extension_load import LpacWorker, LOAD_CODES, disposable_bundle
    from .check_lpac_python_pe import inspect_python_pe
except ImportError:  # Direct hosted script invocation.
    from check_lpac_extension_load import LpacWorker, LOAD_CODES, disposable_bundle
    from check_lpac_python_pe import inspect_python_pe

DEPENDENCIES = frozenset(("python313.dll", "vcruntime140.dll", "vcruntime140_1.dll", "kernel32.dll",
    "kernelbase.dll", "ntdll.dll", "ws2_32.dll", "ucrtbase.dll", "advapi32.dll", "bcrypt.dll",
                          "crypt32.dll", "msvcrt.dll", "api-ms-win-crt-conio-l1-1-0.dll",
                          "api-ms-win-crt-convert-l1-1-0.dll", "api-ms-win-crt-environment-l1-1-0.dll",
                          "api-ms-win-crt-filesystem-l1-1-0.dll", "api-ms-win-crt-heap-l1-1-0.dll",
                          "api-ms-win-crt-locale-l1-1-0.dll", "api-ms-win-crt-math-l1-1-0.dll",
                          "api-ms-win-crt-multibyte-l1-1-0.dll", "api-ms-win-crt-process-l1-1-0.dll",
                          "api-ms-win-crt-runtime-l1-1-0.dll", "api-ms-win-crt-stdio-l1-1-0.dll",
                          "api-ms-win-crt-string-l1-1-0.dll", "api-ms-win-crt-time-l1-1-0.dll",
                          "api-ms-win-crt-utility-l1-1-0.dll"))
MAX_PROBES = 8  # Each observation stages an entire runtime in a fresh LPAC.
STAGED_CODES = LOAD_CODES | {89: "staged_file_missing", 91: "staged_file_unavailable",
                            97: "loaded_image_mismatch", 98: "loaded_image_unverified"}


def select_dependencies(core: list[str], extension: list[str]) -> tuple[list[tuple[str, str]], int]:
    """Return only fixed names, their origin, and a count of unprobed names."""
    if (not isinstance(core, list) or not isinstance(extension, list) or len(core) > 128 or len(extension) > 128
            or any(not isinstance(name, str) or name != name.casefold() for name in core + extension)):
        raise ValueError("invalid import metadata")
    core_names, extension_names = set(core), set(extension)
    names = core_names | extension_names
    eligible = sorted(names & DEPENDENCIES)
    if len(eligible) > MAX_PROBES:
        # Prefer the direct extension imports, then the staged runtime and
        # remaining core imports. Count every omitted name as unprobed.
        eligible.sort(key=lambda name: (name not in extension_names,
            name not in {"python313.dll", "vcruntime140.dll", "vcruntime140_1.dll"}, name))
        eligible = sorted(eligible[:MAX_PROBES])
    selected = [(name, "both" if name in core_names and name in extension_names else
                 "core" if name in core_names else "socket") for name in eligible]
    return selected, len(names) - len(selected)


def probe(bundle: Path, rustc: str, system_root: str) -> list[str]:
    if LpacWorker is None:
        raise ValueError("LPAC unavailable")
    core = inspect_python_pe(bundle / "_internal" / "python313.dll", include_imports=True)["imports"]
    socket = inspect_python_pe(bundle / "_internal" / "_socket.pyd", include_imports=True)["imports"]
    selected, unprobed = select_dependencies(core, socket)
    if not selected:
        raise ValueError("no fixed dependencies")
    executable = bundle / ("omnix-lpac-dependencies-" + uuid.uuid4().hex + ".exe")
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
        for name, origin in selected:
            arguments = ("runtime-load-socket-dependency", name)
            host = subprocess.run([str(executable), *arguments], env=env, capture_output=True, timeout=15, check=False)
            if host.returncode not in LOAD_CODES:
                raise ValueError("host dependency control unavailable")
            if host.returncode != 0:
                lines.append(f"LPAC dependency: name={name} origin={origin} host={LOAD_CODES[host.returncode]} lpac=not_run")
                continue
            with LpacWorker(executable, arguments, stage_bundle=True, immutable_runtime=True) as worker:
                code = worker.wait(15_000)
            if code not in LOAD_CODES:
                raise ValueError("dependency observation unavailable")
            lines.append(f"LPAC dependency: name={name} origin={origin} host=loaded lpac={LOAD_CODES[code]}")
        # This fixed probe checks the exact staged image with a narrower,
        # per-call DLL search scope. A failing host control cannot prove LPAC.
        arguments = ("runtime-load-staged-vcruntime", "vcruntime140.dll")
        host = subprocess.run([str(executable), *arguments], env=env, capture_output=True, timeout=15, check=False)
        if host.returncode not in STAGED_CODES:
            raise ValueError("staged runtime host control unavailable")
        lpac = "not_run"
        if host.returncode == 0:
            with LpacWorker(executable, arguments, stage_bundle=True, immutable_runtime=True) as worker:
                code = worker.wait(15_000)
            if code not in STAGED_CODES:
                raise ValueError("staged runtime observation unavailable")
            lpac = STAGED_CODES[code]
        lines.append(f"LPAC staged vcruntime: host={STAGED_CODES[host.returncode]} lpac={lpac}")
        lines.append(f"LPAC dependency unprobed count={unprobed}")
    finally:
        for path in (executable, symbols):
            path.unlink(missing_ok=True)
    return lines


def main() -> int:
    try:
        bundle = disposable_bundle(dict(os.environ))
        rustc, root = shutil.which("rustc"), os.environ.get("SystemRoot")
        if not rustc or not root:
            raise ValueError("toolchain unavailable")
        for line in probe(bundle, rustc, root):
            print(line)
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        print("LPAC dependency observation: unavailable")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
