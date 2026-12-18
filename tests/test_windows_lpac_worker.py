"""Controlled local regression for the product-facing LPAC launch primitive."""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
from pathlib import Path

import pytest

from omnix.windows_lpac_worker import LpacUnavailable, LpacWorker


def test_lpac_launcher_rejects_non_windows_and_invalid_executable():
    if os.name != "nt":
        with pytest.raises(LpacUnavailable, match="unavailable"):
            LpacWorker("/tmp/worker.exe")
    else:
        with pytest.raises(ValueError, match="exact local EXE"):
            LpacWorker("relative-worker.exe")


@pytest.mark.skipif(os.name != "nt" or shutil.which("rustc") is None,
                    reason="controlled Windows native fixture requires rustc")
def test_lpac_launcher_verifies_policy_and_denies_file_network_process_and_child(tmp_path):
    fixture_source = Path(__file__).resolve().parents[1] / "scripts" / "windows_isolation_fixture.rs"
    fixture = tmp_path / "fixture.exe"
    rustup = shutil.which("rustup")
    assert rustup is not None
    rustup_home = Path(rustup).resolve().parents[2] / ".rustup"
    assert rustup_home.is_dir(), "the controlled Rust fixture needs the installed local toolchain"
    system_drive = Path(os.environ["SystemRoot"]).anchor
    program_files_x86 = Path(system_drive) / "Program Files (x86)"
    msvc_roots = sorted((program_files_x86 / "Microsoft Visual Studio").glob("20*/*/VC/Tools/MSVC"))
    assert msvc_roots, "the controlled Rust fixture needs Visual Studio Build Tools"
    msvc_versions = sorted(msvc_roots[-1].iterdir())
    sdk_versions = sorted((program_files_x86 / "Windows Kits" / "10" / "Lib").iterdir())
    assert msvc_versions and sdk_versions
    msvc = msvc_versions[-1]
    sdk = sdk_versions[-1]
    linker = msvc / "bin" / "Hostx64" / "x64" / "link.exe"
    assert linker.is_file()
    compiler_environment = os.environ | {"RUSTUP_HOME": str(rustup_home), "RUSTUP_TOOLCHAIN": "stable",
                                         "USERPROFILE": str(rustup_home.parent), "HOME": str(rustup_home.parent),
                                         "ProgramFiles": str(Path(system_drive) / "Program Files"),
                                         "ProgramFiles(x86)": str(program_files_x86),
                                         "LIB": ";".join(str(path) for path in (msvc / "lib" / "x64", sdk / "um" / "x64", sdk / "ucrt" / "x64"))}
    compiled = subprocess.run(["rustc", "-O", "--edition=2021", "-C", f"linker={linker}",
                               str(fixture_source), "-o", str(fixture)],
                              capture_output=True, text=True, timeout=90, env=compiler_environment)
    assert compiled.returncode == 0, compiled.stderr[-1200:]
    outside = tmp_path / "outside.txt"
    outside.write_text("synthetic boundary marker", encoding="utf-8")
    assert outside.read_text(encoding="utf-8") == "synthetic boundary marker"

    def run(*arguments: str) -> int:
        with LpacWorker(fixture, tuple(arguments), stage_binary=True) as worker:
            assert worker.pid and worker.pid != os.getpid()
            return worker.wait(10_000)

    internal = tmp_path / "_internal"
    internal.mkdir()
    (internal / "fixture-data.txt").write_text("synthetic packaged dependency", encoding="utf-8")
    with LpacWorker(fixture, ("child", "ignored"), stage_bundle=True) as worker:
        staged_data = worker._folder / "_internal" / "fixture-data.txt"
        assert staged_data.read_text(encoding="utf-8") == "synthetic packaged dependency"
        assert worker.wait(10_000) == 60
    assert not staged_data.exists()
    os.link(outside, internal / "linked.txt")
    with pytest.raises(LpacUnavailable, match="safely staged"):
        LpacWorker(fixture, ("child", "ignored"), stage_bundle=True)

    assert run("read", str(outside)) == 20
    assert run("process", str(os.getpid())) == 40
    assert run("child", "ignored") == 60
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as host:
            host.settimeout(2)
            host.connect(listener.getsockname())
        accepted, _ = listener.accept()
        accepted.close()
        assert run("loopback", str(listener.getsockname()[1])) in {30, 30107}
        listener.settimeout(0.1)
        with pytest.raises(socket.timeout):
            listener.accept()

    worker = LpacWorker(fixture, ("child", "ignored"), stage_binary=True)
    assert worker.wait(10_000) == 60
    owned_job = worker._job.value if hasattr(worker._job, "value") else worker._job
    original_kernel = worker._kernel

    class FailedCloseReport:
        def __getattr__(self, name):
            return getattr(original_kernel, name)
        def CloseHandle(self, handle):
            closed = original_kernel.CloseHandle(handle)
            value = handle.value if hasattr(handle, "value") else handle
            return False if value == owned_job else closed

    worker._kernel = FailedCloseReport()
    with pytest.raises(LpacUnavailable, match="owned Job Object did not close"):
        worker.close()
