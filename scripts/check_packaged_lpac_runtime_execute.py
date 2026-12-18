"""Read-only execute-right diagnostic for the actual packaged LPAC bundle.

The native fixture is compiled into the disposable build directory, copied by
the existing LPAC launcher with the same _internal bundle as the real workers,
and removed after use. It never loads Python or contacts a target.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess

from omnix.windows_lpac_worker import LpacWorker


def check_runtime_execute(bundle: Path) -> str:
    bundle = bundle.resolve(strict=True)
    runtime = bundle / "_internal" / "python313.dll"
    if os.name != "nt" or not runtime.is_file() or not (bundle / "omnix-backend.exe").is_file():
        raise RuntimeError("packaged LPAC execute diagnostic requires the actual Windows onedir build")
    rustc = shutil.which("rustc")
    if not rustc:
        raise RuntimeError("packaged LPAC execute diagnostic requires the existing Rust toolchain")
    probe = bundle / "omnix-lpac-runtime-execute-probe.exe"
    if probe.exists():
        raise RuntimeError("disposable LPAC execute probe path is already occupied")
    source = Path(__file__).with_name("windows_isolation_fixture.rs").resolve(strict=True)
    try:
        # This is the trusted CI compiler, not the isolated worker. Use the
        # same runner toolchain environment as test_windows_lpac_boundary.ps1;
        # rustc's MSVC linker needs host SDK variables that vary by runner.
        # LpacWorker below still supplies its own narrow child environment.
        compiled = subprocess.run([rustc, "-O", "--edition=2021", str(source), "-o", str(probe)],
                                  timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if compiled.returncode != 0:
            # Never publish raw compiler output: it can include absolute runner
            # paths or environment details. Preserve only a fixed failure class.
            detail = compiled.stderr.lower()
            cause = ("linker" if b"linker" in detail or b"lnk" in detail else
                     "toolchain" if b"rustup" in detail or b"toolchain" in detail else
                     "filesystem" if b"access is denied" in detail or b"permission denied" in detail else
                     "source" if b"couldn't read" in detail or b"cannot read" in detail else "other")
            raise RuntimeError(f"trusted native LPAC diagnostic compilation failed: {cause}")
        system_root = os.environ.get("SystemRoot")
        if not system_root:
            raise RuntimeError("Windows system root is unavailable for the execute positive control")
        host_env = {"LOCALAPPDATA": str(bundle), "SystemRoot": system_root,
                    "WINDIR": system_root, "PATH": str(Path(system_root) / "System32")}
        host = subprocess.run([str(probe), "runtime-execute-bundle", "python313.dll"],
                              env=host_env, timeout=10, capture_output=True)
        if host.returncode != 0:
            raise RuntimeError("host positive control could not execute the staged Python DLL file")
        with LpacWorker(probe, ("runtime-execute-bundle", "python313.dll"), stage_bundle=True) as worker:
            code = worker.wait(15_000)
        if code == 0:
            return "staged Python DLL read and FILE_EXECUTE allowed; Python load denial lies beyond the file execute check"
        if code == 25:
            return "staged Python DLL read allowed but FILE_EXECUTE denied for the actual LPAC token"
        if code == 20:
            return "staged Python DLL read denied for the actual LPAC token"
        if code == 26:
            return "staged Python DLL FILE_EXECUTE failed for an unclassified reason"
        raise RuntimeError("LPAC execute probe did not return a recognised diagnostic category")
    finally:
        probe.unlink(missing_ok=True)


if __name__ == "__main__":
    selected = os.environ.get("OMNIX_LPAC_ONEDIR")
    if not selected:
        raise SystemExit("OMNIX_LPAC_ONEDIR must name the built onedir backend")
    print("LPAC runtime execute diagnostic: " + check_runtime_execute(Path(selected)))
