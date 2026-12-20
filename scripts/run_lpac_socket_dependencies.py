"""Opt-in hosted-only copy and cleanup for the fixed LPAC dependency probe."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import uuid

try:
    from .cleanup_lpac_cpython_experiment import create_experiment, remove_experiment, _checked
    from .check_lpac_experimental_core import (check_protected_workers, check_socket_dependencies,
                                               check_socket_extension, check_worker_matrix)
    from .check_lpac_socket_manifest import check_socket_manifest, prepare_worker_comparison, prepare_dependency_comparison
except ImportError:  # Direct hosted script invocation.
    from cleanup_lpac_cpython_experiment import create_experiment, remove_experiment, _checked
    from check_lpac_experimental_core import (check_protected_workers, check_socket_dependencies,
                                              check_socket_extension, check_worker_matrix)
    from check_lpac_socket_manifest import check_socket_manifest, prepare_worker_comparison, prepare_dependency_comparison


def check_manifest_free_workers(bundle: Path, environment: dict[str, str]) -> bool:
    """Run exact synthetic worker checks only after verifying the disposable images."""
    prepare_worker_comparison(bundle, environment)
    return check_host_and_protected_workers(bundle, environment, "manifest-free")


def check_host_and_protected_workers(bundle: Path, environment: dict[str, str], label: str,
                                     *, collect_matrix_on_failure: bool = False) -> bool:
    """Run positive host controls and the unchanged actual protected worker checks."""
    if label not in {"manifest-free", "core-dependencies", "instrumented-importer", "manifest-id3", "no-dll-manifest"}:
        raise ValueError("unknown diagnostic variant")
    root = environment.get("SystemRoot") or environment.get("SYSTEMROOT")
    if not root:
        raise ValueError("host control unavailable")
    host_env = {"SystemRoot": root, "WINDIR": root, "PATH": str(Path(root) / "System32")}
    source = 'password = "synthetic-placeholder"\n'
    controls = (
        ("provider", "--provider-worker", {"parent_pid": 0},
         {"type": "error", "error": "Provider worker parent is unavailable"}, 1),
        ("guardian", "--guardian-secret-worker", {"version": 1, "kind": "python_secret_candidates", "source": source},
         {"version": 1, "sha256": hashlib.sha256(source.encode()).hexdigest(), "line_count": 1, "lines": [1]}, 0),
    )
    for kind, argument, request, expected, code in controls:
        result = subprocess.run([str(bundle / "omnix-backend.exe"), argument],
                                input=json.dumps(request).encode() + b"\n", env=host_env,
                                capture_output=True, timeout=30, check=False)
        try:
            from .check_packaged_lpac_protocol_boundaries import _unique_response_fields
        except ImportError:
            from check_packaged_lpac_protocol_boundaries import _unique_response_fields
        try:
            valid = (result.returncode == code and len(result.stdout) <= 4096 and len(result.stderr) <= 4096
                     and json.loads(result.stdout, object_pairs_hook=_unique_response_fields) == expected)
        except (ValueError, UnicodeError):
            valid = False
        if not valid:
            print(f"LPAC {label} host control: kind={kind} result=failed")
            return False
        print(f"LPAC {label} host control: kind={kind} result=passed")
    protected = check_protected_workers(bundle, environment)
    print(f"LPAC {label} protected workers: result={protected}")
    if protected != "passed" and not collect_matrix_on_failure:
        return False
    matrix = check_worker_matrix(bundle, environment)
    print(f"LPAC {label} worker matrix: result={'passed' if matrix else 'failed'}")
    return protected == "passed" and matrix


def check_core_dependency_workers(bundle: Path, environment: dict[str, str]) -> bool:
    """Compare a second fixed variant without altering product routing."""
    changed = prepare_dependency_comparison(bundle, environment)
    print(f"LPAC core-dependency manifest copies changed={len(changed)}")
    if not changed:
        print("LPAC core-dependency worker comparison: unavailable")
        return False
    return check_host_and_protected_workers(bundle, environment, "core-dependencies")


def copy_bundle(source: Path, destination: Path, *, executable_name: str = "omnix-backend.exe") -> None:
    """Copy a bounded plain-file build into a new owned directory, verifying bytes."""
    if source.absolute() != source.resolve(strict=True) or not stat.S_ISDIR(_checked(source).st_mode):
        raise ValueError("invalid build directory")
    if executable_name not in {"omnix-backend.exe", "omnix-isolated-worker.exe"}:
        raise ValueError("unexpected executable")
    if destination.exists() or not (source / executable_name).is_file() or not (source / "_internal").is_dir():
        raise ValueError("invalid build directory")
    pending = [(source, Path(), 0)]
    files, directories, total = [], [], 0
    while pending:
        directory, relative, depth = pending.pop()
        if depth > 12:
            raise ValueError("build exceeds bounds")
        _checked(directory)
        directories.append(relative)
        with os.scandir(directory) as entries:
            for entry in entries:
                path = Path(entry.path)
                info = _checked(path)
                if len(files) + len(directories) + len(pending) >= 2500:
                    raise ValueError("build exceeds bounds")
                if stat.S_ISDIR(info.st_mode):
                    pending.append((path, relative / entry.name, depth + 1))
                else:
                    total += info.st_size
                    if info.st_size > 400_000_000 or total > 750_000_000:
                        raise ValueError("build exceeds bounds")
                    files.append((path, relative / entry.name, info.st_size))
    destination.mkdir()
    for relative in directories:
        if relative != Path():
            (destination / relative).mkdir(parents=True, exist_ok=False)
    for path, relative, size in files:
        _checked(path)
        digest = hashlib.sha256()
        copied = 0
        with path.open("rb") as original, (destination / relative).open("xb") as output:
            while chunk := original.read(1024 * 1024):
                copied += len(chunk)
                if copied > size:
                    raise ValueError("build changed during copy")
                digest.update(chunk)
                output.write(chunk)
        with (destination / relative).open("rb") as output:
            if copied != size or hashlib.file_digest(output, "sha256").digest() != digest.digest():
                raise ValueError("build copy verification failed")


def main() -> int:
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_DEPENDENCY_DIAGNOSTIC") != "1" or not os.environ.get("RUNNER_TEMP")):
        print("LPAC dependency experiment: hosted opt-in required")
        return 1
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    identity = uuid.uuid4().hex
    root = temp / ("omnix-cpython-experiment-" + identity)
    created = False
    success = False
    try:
        create_experiment(root, temp, identity)
        created = True
        bundle = root / "bundle"
        copy_bundle(Path("dist/omnix-backend").absolute(), bundle)
        environment = dict(os.environ)
        # Collect both observations even if the first is inconclusive.
        extension = check_socket_extension(bundle, environment)
        dependencies = check_socket_dependencies(bundle, environment)
        manifest_bundle = root / "manifest-bundle"
        copy_bundle(Path("dist/omnix-backend").absolute(), manifest_bundle)
        manifest = check_socket_manifest(manifest_bundle, environment)
        workers = check_manifest_free_workers(manifest_bundle, environment) if manifest else False
        core_dependencies = check_core_dependency_workers(manifest_bundle, environment) if manifest else False
        success = extension and dependencies and manifest and workers and core_dependencies
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        print("LPAC dependency experiment: unavailable")
    finally:
        if created:
            try:
                remove_experiment(root, temp, identity)
            except (OSError, ValueError):
                print("LPAC dependency experiment cleanup: unverified")
                success = False
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
