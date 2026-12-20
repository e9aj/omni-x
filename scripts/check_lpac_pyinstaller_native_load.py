"""Hosted-only, fixed-target native comparison for PyInstaller's Python load.

PyInstaller 6.22.3 sets the application home with SetDllDirectoryW and loads
the Python DLL with LOAD_WITH_ALTERED_SEARCH_PATH. This probe reproduces those
two operations in a disposable native process. It never calls Python exports.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from omnix.windows_lpac_worker import LpacWorker

if __package__:
    from .check_lpac_python_pe import inspect_python_pe
    from .run_lpac_socket_dependencies import copy_bundle
    from .verify_packaged_isolated_worker import verify_archive
else:
    from check_lpac_python_pe import inspect_python_pe
    from run_lpac_socket_dependencies import copy_bundle
    from verify_packaged_isolated_worker import verify_archive

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "desktop/src-tauri/binaries/isolated-worker"
SOURCE = ROOT / "scripts/lpac_pyinstaller_native_probe.rs"
RESULTS = {
    0: "loaded", 80: "access_denied", 81: "module_missing", 82: "initialisation_failed",
    83: "other_loader_error", 84: "activation_error", 85: "image_format_error",
    86: "invalid_parameter", 87: "signature_error", 93: "stage_unavailable",
    97: "unexpected_image", 98: "identity_unverified", 99: "directory_setup_failed",
    88: "resource_data_missing", 89: "resource_type_missing",
    90: "resource_name_missing", 91: "resource_language_missing",
}

ACTCTX_RESULTS = RESULTS | {0: "context_created"}


def probe_variants(compiler: str, bundle: Path):
    """Compile separate fixed probes; neither variant accepts runtime arguments."""
    for label, cfg, results in (("load", [], RESULTS), ("actctx", ["--cfg", "actctx_probe"], ACTCTX_RESULTS)):
        probe = bundle / f"omnix-lpac-native-{label}-probe.exe"
        if probe.exists():
            raise ValueError("unexpected probe identity")
        compiled = subprocess.run([compiler, "-O", "--edition=2021", *cfg, "-C", "panic=abort", "-C",
                                   "default-linker-libraries=no", "-C", "link-arg=/ENTRY:mainCRTStartup",
                                   "-C", "link-arg=/SUBSYSTEM:CONSOLE", str(SOURCE), "-o", str(probe)],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60, check=False)
        if compiled.returncode != 0 or not probe.is_file():
            raise ValueError("native probe compilation failed")
        verify_probe_imports(probe)
        yield label, probe, results


def verify_probe_imports(executable: Path) -> None:
    """Reject preloaded runtime or networking dependencies before either run."""
    metadata = inspect_python_pe(executable, include_imports=True)
    if [name.lower() for name in metadata["imports"]] != ["kernel32.dll"] or metadata["delay_imports"]:
        raise ValueError("native probe imports are unverified")


def require_hosted() -> Path:
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_NATIVE_LOAD_DIAGNOSTIC") != "1"
            or os.environ.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC") != "1"
            or not os.environ.get("RUNNER_TEMP")):
        raise ValueError("hosted diagnostic required")
    root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("runner temporary storage unavailable")
    return root


def run() -> None:
    temporary = require_hosted()
    compiler = shutil.which("rustc")
    system = os.environ.get("SystemRoot")
    if not compiler or not system:
        raise ValueError("host control unavailable")
    verify_archive(BUNDLE / "omnix-isolated-worker.exe")
    with tempfile.TemporaryDirectory(prefix="omnix-lpac-native-load-", dir=temporary) as folder:
        bundle = Path(folder) / "bundle"
        copy_bundle(BUNDLE, bundle, executable_name="omnix-isolated-worker.exe")
        host_env = {"SystemRoot": system, "WINDIR": system, "PATH": str(Path(system) / "System32")}
        for label, probe, results in probe_variants(compiler, bundle):
            host = subprocess.run([str(probe)], env=host_env, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=15, check=False)
            if host.returncode != 0:
                raise ValueError("native host positive control failed")
            print(f"LPAC native Python {label}: host={results[0]}")
            with LpacWorker(probe, (), stage_bundle=True, immutable_runtime=True) as worker:
                code = worker.wait(15_000)
            if code not in results:
                raise ValueError("native LPAC result unavailable")
            print(f"LPAC native Python {label}: protected={results[code]}")


if __name__ == "__main__":
    try:
        run()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        print("LPAC native Python load: unavailable")
        raise SystemExit(1) from None
