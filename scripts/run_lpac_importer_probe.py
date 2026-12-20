"""Run a disposable instrumented PyInstaller build on a hosted Windows runner."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

try:
    from .cleanup_lpac_cpython_experiment import create_experiment, remove_experiment
    from .prepare_lpac_importer_probe import prepare_package
    from .run_lpac_socket_dependencies import check_host_and_protected_workers, copy_bundle
    from .check_lpac_socket_manifest import prepare_disposable_images, prepare_worker_comparison
    from .check_lpac_extension_load import _plain_file_or_directory, probe_socket_extension
    from .check_lpac_ctypes_manifest import check_ctypes_manifest
    from .check_lpac_ctypes_dependencies import check_ctypes_dependencies
except ImportError:
    from cleanup_lpac_cpython_experiment import create_experiment, remove_experiment
    from prepare_lpac_importer_probe import prepare_package
    from run_lpac_socket_dependencies import check_host_and_protected_workers, copy_bundle
    from check_lpac_socket_manifest import prepare_disposable_images, prepare_worker_comparison
    from check_lpac_extension_load import _plain_file_or_directory, probe_socket_extension
    from check_lpac_ctypes_manifest import check_ctypes_manifest
    from check_lpac_ctypes_dependencies import check_ctypes_dependencies


def verify_embedded_importer(executable: Path, source: Path, reader_factory=None) -> None:
    """Check the locally built archive contains the fixed instrumentation markers."""
    if reader_factory is None:
        from PyInstaller.archive.readers import CArchiveReader
        reader_factory = CArchiveReader
    reader = reader_factory(str(executable))
    entry = reader.toc.get("pyimod02_importers")
    if not entry or len(entry) != 5 or entry[4] != "m" or not 0 < entry[1] <= 2_000_000 or not 0 < entry[2] <= 2_000_000:
        raise ValueError("instrumented importer archive entry is unavailable")
    # The archive is produced by this job from the pinned local tool, and the
    # entry is bounded before extraction. The code is inspected without execution.
    payload = reader.extract("pyimod02_importers")
    if len(payload) != entry[2]:
        raise ValueError("instrumented importer archive size is invalid")
    expected = compile(source.read_bytes(), "pyimod02_importers.py", "exec", dont_inherit=True, optimize=0)
    markers = (b"OMNIX_LPAC_IMPORTER_PROBE:", b"OMNIX_LPAC_IMPORTER_ERROR:",
               b"class_finder", b"class_loader", b"class_resource", b"class_entrypoint")
    if not all(marker.decode("ascii") in repr(expected.co_consts) for marker in markers[2:]):
        raise ValueError("instrumented importer source is invalid")
    # PyInstaller rewrites code filenames and marshal reference flags, so
    # byte-for-byte comparison is unreliable. Inspect fixed markers without
    # deserialising or executing the archive's code.
    if not all(marker in payload for marker in markers):
        raise ValueError("instrumented importer was not embedded")
    if b"OMNIX_LPAC_IMPORTER_WINERROR:" not in payload:
        raise ValueError("instrumented WinError probe was not embedded")


def prepare_worker_variant(root: Path, source: Path, environment: dict[str, str]) -> Path:
    """Prepare the same verified diagnostic image variant used by the worker comparison.

    The instrumented Python importer cannot run while the unmodified core fails
    at native DLL load. Keep the original build and its independent copy intact.
    """
    original, variant = root / "bundle", root / "manifest-bundle"
    copy_bundle(source, original)
    copy_bundle(source, variant)
    if not prepare_disposable_images(variant, environment):
        raise ValueError("diagnostic image preparation unavailable")
    prepare_worker_comparison(variant, environment)
    return variant


def observe_ctypes(bundle: Path, rustc: str, system_root: str) -> str:
    """Enable immutable diagnostic staging only for this hosted observation."""
    if (os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC") != "1"):
        raise ValueError("hosted diagnostic required")
    previous = os.environ.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC")
    try:
        os.environ["OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"] = "1"
        observation, _ = probe_socket_extension(bundle, rustc, system_root, preload_core=True, ctypes=True)
        check_ctypes_manifest(bundle, dict(os.environ), rustc, system_root)
        for line in check_ctypes_dependencies(bundle, dict(os.environ), rustc, system_root):
            print(line)
        return observation
    finally:
        if previous is None:
            os.environ.pop("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC", None)
        else:
            os.environ["OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"] = previous


def main() -> int:
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC") != "1" or not os.environ.get("RUNNER_TEMP")):
        print("LPAC importer probe: hosted opt-in required")
        return 1
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    identity = uuid.uuid4().hex
    root = temp / ("omnix-cpython-experiment-" + identity)
    created = False
    success = False
    try:
        create_experiment(root, temp, identity)
        created = True
        prepare_package(root / "tool")
        repo = Path(__file__).resolve().parents[1]
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join((str(root / "tool"), str(repo / "src")))
        env["PYTHONNOUSERSITE"] = "1"
        env["PYINSTALLER_CONFIG_DIR"] = str(root / "cache")
        command = [sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", "--noupx", "--onedir",
                   "--name", "omnix-backend", "--paths", str(repo / "src"), "--distpath", str(root / "dist"),
                   "--workpath", str(root / "work"), "--specpath", str(root / "spec"),
                   str(repo / "src" / "omnix_backend_entry.py")]
        build = subprocess.run(command, cwd=repo, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=420, check=False)
        if build.returncode != 0:
            print("LPAC importer probe: diagnostic build unavailable")
        else:
            source = root / "dist" / "omnix-backend"
            verify_embedded_importer(source / "omnix-backend.exe",
                                     root / "tool" / "PyInstaller" / "loader" / "pyimod02_importers.py")
            print("LPAC importer probe: embedded instrumentation verified")
            bundle = prepare_worker_variant(root, source, dict(os.environ))
            check_env = dict(os.environ, OMNIX_LPAC_ONEDIR=str(bundle), OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC="1")
            success = check_host_and_protected_workers(bundle, check_env, "instrumented-importer")
            # Observe the fixed extension after the unchanged worker controls.
            extension = bundle / "_internal" / "_ctypes.pyd"
            rustc = shutil.which("rustc")
            system_root = os.environ.get("SystemRoot") or os.environ.get("SYSTEMROOT")
            if (rustc and system_root and _plain_file_or_directory(extension, False)
                    and 0 < extension.stat().st_size <= 64 * 1024 * 1024):
                print(observe_ctypes(bundle, rustc, system_root))
            else:
                print("LPAC ctypes after core load: observation unavailable")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        print("LPAC importer probe: unavailable")
    finally:
        if created:
            try:
                remove_experiment(root, temp, identity)
            except (OSError, ValueError):
                print("LPAC importer probe cleanup: unverified")
                success = False
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
