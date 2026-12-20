"""Hosted-only fixed _socket.pyd loader diagnostic. No Python initialiser is called."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import stat
import subprocess
import uuid

try:
    from omnix.windows_lpac_worker import LpacWorker
except (ImportError, OSError):
    LpacWorker = None


LOAD_CODES = {
    0: "loaded", 80: "access_denied", 81: "module_missing", 82: "initialisation_failed",
    83: "unclassified", 84: "sxs_configuration", 85: "invalid_image",
    86: "invalid_parameter", 87: "signature_failed", 88: "procedure_missing",
}
PRELOAD_CODES = LOAD_CODES | {100 + code: "core_" + name for code, name in LOAD_CODES.items() if code != 0}


def marker(host_code: int | None, lpac_code: int | None, *, preload_core: bool = False) -> str:
    """Format only fixed labels and recognised exit codes."""
    codes = PRELOAD_CODES if preload_core else LOAD_CODES
    label = "LPAC socket after core load" if preload_core else "LPAC socket extension load"
    host = codes.get(host_code, "unavailable") if host_code is not None else "unavailable"
    lpac = codes.get(lpac_code, "unavailable") if lpac_code is not None else "not_run"
    return (f"{label}: host={host} host_code={host_code if host_code in codes else 'none'} "
            f"lpac={lpac} lpac_code={lpac_code if lpac_code in codes else 'none'}")


def _plain_file_or_directory(path: Path, directory: bool) -> bool:
    try:
        info = path.lstat()
        return (not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400
                and (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)))
    except OSError:
        return False


def disposable_bundle(environment: dict[str, str]) -> Path:
    """Require the hosted experiment and a non-redirected temporary bundle."""
    if (os.name != "nt" or environment.get("GITHUB_ACTIONS") != "true"
            or environment.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or not (environment.get("OMNIX_LPAC_CPYTHON_EXPERIMENT") == "1"
                    or environment.get("OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC") == "1")
            or environment.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC") != "1"):
        raise ValueError("hosted experiment required")
    root = Path(environment["RUNNER_TEMP"]).resolve(strict=True)
    supplied = Path(environment["OMNIX_LPAC_ONEDIR"])
    if not supplied.is_absolute() or not supplied.is_relative_to(root) or supplied == root:
        raise ValueError("disposable bundle required")
    if any(not _plain_file_or_directory(path, True) for path in (supplied, *supplied.parents)
           if path == root or path.is_relative_to(root)):
        raise ValueError("redirected bundle")
    if supplied.resolve(strict=True) != supplied:
        raise ValueError("redirected bundle")
    internal = supplied / "_internal"
    extension = internal / "_socket.pyd"
    core = internal / "python313.dll"
    if (not _plain_file_or_directory(internal, True) or not _plain_file_or_directory(extension, False)
            or not _plain_file_or_directory(core, False) or not 0 < core.stat().st_size <= 64 * 1024 * 1024
            or not _plain_file_or_directory(supplied / "omnix-backend.exe", False)
            or not 0 < extension.stat().st_size <= 64 * 1024 * 1024):
        raise ValueError("fixed extension unavailable")
    return supplied


def probe_socket_extension(bundle: Path, rustc: str, system_root: str, *, preload_core: bool = False,
                           ctypes: bool = False) -> tuple[str, bool]:
    """Compile the fixed fixture into the disposable bundle and run both controls."""
    def result(host, lpac):
        label = marker(host, lpac, preload_core=preload_core)
        return label.replace("LPAC socket after core load", "LPAC ctypes after core load") if ctypes else label

    if ctypes and not preload_core:
        return result(None, None), False
    if LpacWorker is None:
        return result(None, None), False
    source = Path(__file__).with_name("windows_isolation_fixture.rs")
    executable = bundle / ("omnix-lpac-socket-" + uuid.uuid4().hex + ".exe")
    symbols = executable.with_suffix(".pdb")
    if executable.exists() or symbols.exists():
        return result(None, None), False
    host_code = lpac_code = None
    cleanup_ok = True
    try:
        compiled = subprocess.run([rustc, "-O", "--edition=2021", str(source), "-o", str(executable)],
                                  capture_output=True, timeout=60, check=False)
        if compiled.returncode != 0:
            return result(None, None), False
        codes = PRELOAD_CODES if preload_core else LOAD_CODES
        arguments = (("runtime-load-ctypes-after-core", "_ctypes.pyd") if ctypes else
                     ("runtime-load-socket-after-core" if preload_core else "runtime-load-socket-extension", "_socket.pyd"))
        host_environment = {"LOCALAPPDATA": str(bundle), "SystemRoot": system_root, "WINDIR": system_root,
                            "PATH": str(Path(system_root) / "System32")}
        host = subprocess.run([str(executable), *arguments], env=host_environment,
                              capture_output=True, timeout=15, check=False)
        host_code = host.returncode if host.returncode in codes else None
        if host_code == 0:
            with LpacWorker(executable, arguments, stage_bundle=True, immutable_runtime=True) as worker:
                observed = worker.wait(15_000)
                lpac_code = observed if observed in codes else None
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        # A failed worker cleanup is inconclusive even if wait returned a code.
        lpac_code = -1 if host_code == 0 else None
    finally:
        for path in (executable, symbols):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                cleanup_ok = False
    if not cleanup_ok:
        return result(None, None), False
    return result(host_code, lpac_code), host_code == 0 and lpac_code in codes


def main() -> int:
    try:
        bundle = disposable_bundle(dict(os.environ))
        rustc, system_root = shutil.which("rustc"), os.environ.get("SystemRoot")
        if not rustc or not system_root:
            raise ValueError("toolchain unavailable")
        output, completed = probe_socket_extension(bundle, rustc, system_root)
        preload_output, preload_completed = probe_socket_extension(bundle, rustc, system_root, preload_core=True)
        output += "\n" + preload_output
        completed = completed and preload_completed
    except Exception:
        output, completed = marker(None, None) + "\n" + marker(None, None, preload_core=True), False
    print(output)
    return 0 if completed else 1


if __name__ == "__main__":
    raise SystemExit(main())
