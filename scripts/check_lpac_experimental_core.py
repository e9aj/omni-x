"""Run exact worker checks against a disposable copy with an experimental core."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_core_manifest(path: Path) -> None:
    """Read the PE manifest as data without loading executable code."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LoadLibraryExW.argtypes = [wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD]
    kernel.LoadLibraryExW.restype = wintypes.HMODULE
    kernel.FindResourceW.argtypes = [wintypes.HMODULE, ctypes.c_void_p, ctypes.c_void_p]
    kernel.FindResourceW.restype = wintypes.HANDLE
    kernel.SizeofResource.argtypes = [wintypes.HMODULE, wintypes.HANDLE]
    kernel.SizeofResource.restype = wintypes.DWORD
    kernel.LoadResource.argtypes = [wintypes.HMODULE, wintypes.HANDLE]
    kernel.LoadResource.restype = wintypes.HANDLE
    kernel.LockResource.argtypes = [wintypes.HANDLE]
    kernel.LockResource.restype = ctypes.c_void_p
    kernel.FreeLibrary.argtypes = [wintypes.HMODULE]
    handle = kernel.LoadLibraryExW(str(path), None, 0x22)  # data file / image resource
    if not handle:
        raise ValueError("experimental core resource unavailable")
    try:
        resource = kernel.FindResourceW(handle, 2, 24)  # DLL manifest, RT_MANIFEST
        size = kernel.SizeofResource(handle, resource) if resource else 0
        if not 1 <= size <= 1024 * 1024:
            raise ValueError("experimental core manifest unavailable")
        loaded = kernel.LoadResource(handle, resource)
        address = kernel.LockResource(loaded) if loaded else None
        if not address:
            raise ValueError("experimental core manifest unavailable")
        root = ET.fromstring(ctypes.string_at(address, size).rstrip(b"\0"))
    finally:
        kernel.FreeLibrary(handle)
    level = root.find(".//{urn:schemas-microsoft-com:asm.v3}requestedExecutionLevel")
    if (level is None or level.attrib != {"level": "asInvoker", "uiAccess": "false"} or
            root.findall("{urn:schemas-microsoft-com:asm.v1}dependency") or
            not root.findall(".//{urn:schemas-microsoft-com:compatibility.v1}supportedOS")):
        raise ValueError("experimental core manifest does not match the intended scope")


def reject_reparse_points(bundle: Path) -> None:
    for directory, dirs, files in os.walk(bundle, followlinks=False):
        for name in dirs + files:
            item = Path(directory) / name
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError("bundle contains a link or reparse point")


def make_experimental_copy(bundle: Path, core: Path, destination: Path) -> tuple[str, str]:
    """Never open the product DLL for writing or replace an existing file."""
    bundle = bundle.resolve(strict=True)
    core = core.resolve(strict=True)
    destination = destination.resolve()
    if destination.exists() or destination.is_relative_to(bundle):
        raise ValueError("destination must be a new directory outside the bundle")
    original = bundle / "_internal" / "python313.dll"
    if (not (bundle / "omnix-backend.exe").is_file() or not original.is_file() or
            not core.is_file() or not 0 < core.stat().st_size <= 64 * 1024 * 1024):
        raise ValueError("required bundle or core unavailable")
    reject_reparse_points(bundle)
    before = digest(original)
    experimental = digest(core)
    if before == experimental:
        raise ValueError("experimental core must differ from the product core")
    def ignore(directory: str, names: list[str]) -> set[str]:
        if Path(directory) == original.parent:
            return {name for name in names if name.casefold() == original.name.casefold()}
        return set()
    shutil.copytree(bundle, destination, ignore=ignore)
    target = destination / "_internal" / original.name
    with core.open("rb") as source, target.open("xb") as output:
        shutil.copyfileobj(source, output)
    if digest(target) != experimental or digest(original) != before:
        raise ValueError("core integrity verification failed")
    return before, experimental


def diagnostic_category(output: bytes) -> str:
    """Expose only the existing checks' fixed diagnostic categories."""
    match = re.search(rb'"stderr_category": "(python_runtime_load|bundle_or_archive|python_import|access_denied|dependency_load|pyinstaller_bootloader|unclassified)"', output)
    return match.group(1).decode("ascii") if match else "unavailable"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--core", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true" or
            os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or
            os.environ.get("OMNIX_LPAC_CPYTHON_EXPERIMENT") != "1"):
        raise SystemExit("hosted Windows experiment required")
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    for path in (args.core, args.destination):
        if not path.resolve().is_relative_to(temp) or path.resolve() == temp:
            raise SystemExit("experiment files must be inside runner temporary storage")
    check_core_manifest(args.core.resolve(strict=True))
    original, experimental = make_experimental_copy(args.bundle, args.core, args.destination)
    print(f"Original core SHA-256={original}; experimental core SHA-256={experimental}")
    env = os.environ.copy()
    env["OMNIX_LPAC_ONEDIR"] = str(args.destination)
    env.pop("OMNIX_LPAC_TRACE_ACTIVE", None)
    failed = False
    for kind, script in (("provider", "scripts/check_packaged_lpac_worker.py"),
                         ("guardian", "scripts/check_packaged_lpac_guardian.py")):
        try:
            result = subprocess.run([sys.executable, script], env=env, capture_output=True, timeout=60)
            passed = result.returncode == 0
            category = diagnostic_category(result.stderr) if not passed else "none"
        except subprocess.TimeoutExpired:
            passed = False
            category = "timeout"
        print(f"Experimental actual LPAC worker: kind={kind} result={'passed' if passed else 'failed'} category={category}")
        failed |= not passed
    if failed:
        raise SystemExit("experimental actual worker checks failed")


if __name__ == "__main__":
    main()
