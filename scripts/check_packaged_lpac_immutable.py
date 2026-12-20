"""Hosted-only actual worker checks using the protected runtime staging experiment."""
import os
from pathlib import Path
import shutil
import subprocess
import uuid

if __package__:
    from .check_packaged_lpac_guardian import check_guardian_worker
    from .check_packaged_lpac_protocol_boundaries import check_packaged_protocol
    from .check_packaged_lpac_worker import _check_packaged_case
else:
    from check_packaged_lpac_guardian import check_guardian_worker
    from check_packaged_lpac_protocol_boundaries import check_packaged_protocol
    from check_packaged_lpac_worker import _check_packaged_case
from omnix.windows_lpac_worker import ImmutableRuntimeError, LpacWorker


def failure_category(error: Exception) -> str:
    """Never expose exception text, paths or subprocess output."""
    if isinstance(error, ImmutableRuntimeError) and error.category in ImmutableRuntimeError.CATEGORIES:
        return error.category
    return "worker_boot"


def winsock_category(code: int) -> str:
    """Map native startup statuses to fixed labels without exposing arbitrary codes."""
    return {0: "success", 10013: "access_denied", 10014: "invalid_buffer",
            10022: "invalid_argument", 10036: "in_progress", 10067: "process_limit",
            10091: "network_not_ready", 10092: "version_unsupported", 10093: "not_initialised",
            10104: "invalid_provider_table", 10105: "invalid_provider",
            10106: "provider_initialisation_failed", 10107: "system_call_failed",
            19999: "cleanup_failed"}.get(code, "other_failure")


def check_winsock_startup(executable: Path) -> None:
    """Compare startup only in disposable hosted processes. No socket is created."""
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_NO_DLL_MANIFEST") != "1"
            or os.environ.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC") != "1"):
        raise ImmutableRuntimeError("host_control")
    for version in ("v11", "v22"):
        arguments = ("runtime-winsock-startup", version)
        try:
            host = subprocess.run([str(executable), *arguments], capture_output=True, timeout=15, check=False)
            if host.returncode != 0 or host.stdout or host.stderr:
                raise ImmutableRuntimeError("host_control")
            with LpacWorker(executable, arguments, stage_bundle=True, immutable_runtime=True) as worker:
                code = worker.wait(15_000)
        except (OSError, subprocess.SubprocessError, TimeoutError):
            raise ImmutableRuntimeError("native_boundary") from None
        print(f"Hosted Winsock startup: version={version} host=success lpac={winsock_category(code)}")


def check_native_access(bundle: Path, *, winsock_diagnostic: bool = False) -> None:
    """Check actual Windows opens against synthetic files without mutating them."""
    rustc = shutil.which("rustc")
    if not rustc:
        raise ImmutableRuntimeError("native_compile")
    source = Path(__file__).with_name("windows_isolation_fixture.rs")
    executable = bundle / ("omnix-lpac-immutable-" + uuid.uuid4().hex + ".exe")
    symbols = executable.with_suffix(".pdb")
    marker = bundle / "_internal" / "omnix-lpac-immutable-fixture.txt"
    if executable.exists() or symbols.exists():
        raise RuntimeError("native fixture path already exists")
    created_marker = False
    try:
        with marker.open("xb") as output:
            created_marker = True
            output.write(b"synthetic fixture")
        try:
            result = subprocess.run([rustc, "-O", "--edition=2021", str(source), "-o", str(executable)],
                                    capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            raise ImmutableRuntimeError("native_compile") from None
        if result.returncode != 0:
            raise ImmutableRuntimeError("native_compile")
        try:
            host = subprocess.run([str(executable), "runtime-immutable-control", "synthetic"],
                                  capture_output=True, timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            raise ImmutableRuntimeError("host_control") from None
        if host.returncode != 0:
            raise ImmutableRuntimeError("host_control")
        with LpacWorker(executable, ("runtime-immutable-probe", "synthetic"),
                        stage_bundle=True, immutable_runtime=True) as worker:
            try:
                if worker.wait(15_000) != 0:
                    raise ImmutableRuntimeError("native_boundary")
            except TimeoutError:
                raise ImmutableRuntimeError("native_boundary") from None
        if winsock_diagnostic:
            check_winsock_startup(executable)
    finally:
        try:
            if executable.exists():
                executable.unlink()
            if symbols.exists():
                symbols.unlink()
            if created_marker:
                marker.unlink()
        except OSError:
            raise ImmutableRuntimeError("cleanup") from None


def main() -> None:
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true" or
            os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or
            os.environ.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC") != "1"):
        raise SystemExit("hosted immutable runtime experiment required")
    bundle = Path(os.environ["OMNIX_LPAC_ONEDIR"]).resolve(strict=True)
    failures = []
    for name, check in (
        ("native-access", lambda: check_native_access(bundle)),
        ("provider", lambda: _check_packaged_case(bundle, "parent-valid", immutable_runtime=True)),
        ("guardian", lambda: check_guardian_worker(bundle, immutable_runtime=True)),
        ("protocol", lambda: check_packaged_protocol(bundle, immutable_runtime=True)),
    ):
        try:
            check()
        except Exception as error:
            failures.append(name)
            print(f"Immutable LPAC actual worker: kind={name} result=failed category={failure_category(error)}")
        else:
            print(f"Immutable LPAC actual worker: kind={name} result=passed")
    if failures:
        raise SystemExit("immutable runtime worker checks failed")


if __name__ == "__main__":
    main()
