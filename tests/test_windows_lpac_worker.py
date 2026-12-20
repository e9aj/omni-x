"""Controlled local regression for the product-facing LPAC launch primitive."""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import ctypes
from ctypes import wintypes
from pathlib import Path

import pytest

from omnix.windows_lpac_worker import (
    LpacUnavailable, LpacWorker, _ACTIVE_PROCESS_LIMIT, _KILL_ON_JOB_CLOSE,
    _system_directories, _verify_job_limits, _verify_no_capabilities,
)
from omnix.process_isolation import _ExtendedLimitInformation


def test_product_runtime_requires_verified_gate_and_cannot_use_diagnostic_attach(monkeypatch):
    import omnix.windows_lpac_worker as runtime

    with pytest.raises(LpacUnavailable, match="verified protected product runtime"):
        LpacWorker("unused.exe", stage_bundle=True, product_runtime=True)
    monkeypatch.setattr(runtime, "PRODUCT_LPAC_RUNTIME_VERIFIED", True)
    for options in ({"stage_bundle": False}, {"stage_bundle": True, "immutable_runtime": True},
                    {"stage_bundle": True, "diagnostic_attach": lambda *_: None}):
        with pytest.raises(LpacUnavailable, match="verified protected product runtime"):
            LpacWorker("unused.exe", product_runtime=True, **options)


def test_system_directories_use_kernel_results_not_inherited_environment(tmp_path, monkeypatch):
    windows = tmp_path / "Windows"
    system = windows / "System32"
    system.mkdir(parents=True)
    monkeypatch.setenv("SystemRoot", str(tmp_path / "untrusted"))
    monkeypatch.setenv("PATH", str(tmp_path / "untrusted"))

    def result(path):
        def api(buffer, capacity):
            assert capacity == len(buffer)
            buffer.value = str(path)
            return len(buffer.value)
        return api

    kernel = type("Kernel", (), {})()
    kernel.GetSystemWindowsDirectoryW = result(windows)
    kernel.GetSystemDirectoryW = result(system)
    assert _system_directories(kernel) == (windows.resolve(), system.resolve())

    for bad in (lambda _buffer, _size: 0, lambda _buffer, size: size,
                result(tmp_path), result(windows / "missing")):
        kernel.GetSystemDirectoryW = bad
        with pytest.raises(LpacUnavailable, match="Windows system directory"):
            _system_directories(kernel)


def test_system_directory_rejects_environment_separators(tmp_path):
    windows = tmp_path / "Windows;untrusted"
    windows.mkdir()
    def api(buffer, _size):
        buffer.value = str(windows)
        return len(buffer.value)
    kernel = type("Kernel", (), {"GetSystemWindowsDirectoryW": staticmethod(api)})()
    with pytest.raises(LpacUnavailable, match="Windows system directory is invalid"):
        _system_directories(kernel)


@pytest.mark.skipif(os.name != "nt", reason="Windows system directory APIs required")
def test_system_directories_are_real_windows_directories(monkeypatch, tmp_path):
    from omnix.windows_lpac_worker import _native

    kernel, *_ = _native()
    monkeypatch.setenv("SystemRoot", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path))
    windows, system = _system_directories(kernel)
    assert windows != tmp_path and windows.is_dir() and system.is_dir()
    assert system.parent == windows


@pytest.mark.parametrize("protected", [False, True])
def test_launch_uses_verified_runtime_directory_only_for_protected_experiment(tmp_path, monkeypatch, protected):
    seen = []
    environments = []

    class Kernel:
        def GetSystemWindowsDirectoryW(self, buffer, _size):
            buffer.value = str(tmp_path)
            return len(buffer.value)

        def GetSystemDirectoryW(self, buffer, _size):
            buffer.value = str(tmp_path / "System32")
            return len(buffer.value)

        def InitializeProcThreadAttributeList(self, _list, _count, _flags, size):
            size._obj.value = 128
            return True

        def UpdateProcThreadAttribute(self, *_args):
            return True

        def CreateProcessW(self, *_args):
            seen.append(_args[7])
            environments.append(_args[6][:])
            return False  # Stop before any native process could be created.

        def DeleteProcThreadAttributeList(self, _list):
            pass

    (tmp_path / "System32").mkdir()
    monkeypatch.setenv("SystemRoot", str(tmp_path / "untrusted"))
    monkeypatch.setenv("PATH", str(tmp_path / "untrusted"))
    worker = LpacWorker.__new__(LpacWorker)
    worker._kernel = Kernel()
    worker._sid = ctypes.c_void_p(1)
    from omnix.windows_lpac_worker import _ProcessInformation
    worker._process = _ProcessInformation()
    worker._folder = tmp_path / "profile" / "AC" / "Temp"
    worker._runtime_stage_root = tmp_path / "protected" if protected else None
    with pytest.raises(LpacUnavailable, match="could not be created"):
        worker._launch("synthetic.exe", (), None)
    assert seen == [str(worker._runtime_stage_root if protected else worker._folder)]
    assert len(environments) == 1
    entries = dict(entry.split("=", 1) for entry in environments[0].split("\0") if entry)
    assert set(entries) == {"LOCALAPPDATA", "PATH", "SystemRoot", "TEMP", "TMP", "WINDIR"}
    assert entries["SystemRoot"] == entries["WINDIR"] == str(tmp_path)
    assert entries["PATH"] == str(tmp_path / "System32")
    assert str(tmp_path / "untrusted") not in environments[0]


@pytest.mark.parametrize("size,count,success,accepted", [
    (8, 0, True, True), (8, 1, True, False), (8, 0, False, False),
    (0, 0, True, False), (65537, 0, True, False),
])
def test_lpac_capabilities_are_read_back_before_resume(size, count, success, accepted):
    class Advapi:
        def GetTokenInformation(self, _token, info, buffer, _length, returned):
            assert info == 30
            ctypes.cast(returned, ctypes.POINTER(wintypes.DWORD)).contents.value = size
            if buffer is None:
                return False
            ctypes.c_uint32.from_buffer(buffer).value = count
            return success
    if accepted:
        _verify_no_capabilities(Advapi(), 1)
    else:
        with pytest.raises(LpacUnavailable, match="capabilit"):
            _verify_no_capabilities(Advapi(), 1)


@pytest.mark.parametrize("flags,limit,success,accepted", [
    (_KILL_ON_JOB_CLOSE | _ACTIVE_PROCESS_LIMIT, 1, True, True),
    (_KILL_ON_JOB_CLOSE, 1, True, False),
    (_KILL_ON_JOB_CLOSE | _ACTIVE_PROCESS_LIMIT, 2, True, False),
    (_KILL_ON_JOB_CLOSE | _ACTIVE_PROCESS_LIMIT | 0x800, 1, True, False),
    (_KILL_ON_JOB_CLOSE | _ACTIVE_PROCESS_LIMIT, 1, False, False),
])
def test_lpac_job_limits_are_read_back_before_resume(flags, limit, success, accepted):
    class Kernel:
        def QueryInformationJobObject(self, _job, info, buffer, length, _returned):
            assert info == 9 and length == ctypes.sizeof(_ExtendedLimitInformation)
            limits = ctypes.cast(buffer, ctypes.POINTER(_ExtendedLimitInformation)).contents.BasicLimitInformation
            limits.LimitFlags, limits.ActiveProcessLimit = flags, limit
            return success
    if accepted:
        _verify_job_limits(Kernel(), 1)
    else:
        with pytest.raises(LpacUnavailable, match="Job Object limits"):
            _verify_job_limits(Kernel(), 1)


@pytest.mark.parametrize("final_wait,raises", [(0, False), (0x102, True)])
def test_lpac_cleanup_uses_verified_exit_after_job_close_even_if_termination_races(final_wait, raises):
    class Kernel:
        waits = 0
        terminate_attempts = 0

        def CloseHandle(self, _handle):
            return True

        def WaitForSingleObject(self, _handle, _timeout):
            self.waits += 1
            return 0x102 if self.waits == 1 else final_wait

        def TerminateProcess(self, _handle, _code):
            self.terminate_attempts += 1
            return False  # KILL_ON_JOB_CLOSE may already be terminating it.

    worker = LpacWorker.__new__(LpacWorker)
    worker._kernel = Kernel()
    worker._job = ctypes.c_void_p(7)
    worker._process = type("Process", (), {"hProcess": ctypes.c_void_p(8), "hThread": ctypes.c_void_p(9)})()
    worker._sid = ctypes.c_void_p()
    worker._profile_created = False
    worker._staged_files = []
    worker._staged_directories = []
    worker._closed = False
    if raises:
        with pytest.raises(LpacUnavailable, match="worker termination was unverified"):
            worker.close()
    else:
        worker.close()
    assert worker._closed and worker._kernel.waits == 2 and worker._kernel.terminate_attempts == 1


def _synthetic_dpapi_ciphertext() -> bytes:
    """Protect one synthetic byte; return ciphertext, never a host credential."""
    class Blob(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR,
        ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    plain = (ctypes.c_ubyte * 1)(42)
    source = Blob(1, plain)
    encrypted = Blob()
    if not crypt32.CryptProtectData(ctypes.byref(source), None, None, None, None, 1,
                                    ctypes.byref(encrypted)):
        raise OSError(ctypes.get_last_error(), "synthetic DPAPI fixture could not be protected")
    try:
        return ctypes.string_at(encrypted.data, encrypted.length)
    finally:
        kernel.LocalFree(encrypted.data)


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
    program_files = Path(system_drive) / "Program Files"
    msvc_roots = sorted(root for base in (program_files_x86, program_files)
                        for root in (base / "Microsoft Visual Studio").glob("*/*/VC/Tools/MSVC"))
    sdk_versions = sorted(path for kit in ("10", "11")
                          for path in (program_files_x86 / "Windows Kits" / kit / "Lib").glob("*"))
    assert msvc_roots and sdk_versions, "the controlled fixture requires installed MSVC and Windows SDK libraries"
    msvc_versions = sorted(msvc_roots[-1].glob("*"))
    assert msvc_versions, "the controlled fixture requires the installed MSVC toolset"
    msvc = msvc_versions[-1]
    sdk = sdk_versions[-1]
    linker = msvc / "bin" / "Hostx64" / "x64" / "link.exe"
    assert linker.is_file(), "the controlled fixture requires the MSVC linker"
    compiler_environment = os.environ | {"RUSTUP_HOME": str(rustup_home), "RUSTUP_TOOLCHAIN": "stable",
                                         "USERPROFILE": str(rustup_home.parent), "HOME": str(rustup_home.parent),
                                         "ProgramFiles": str(program_files),
                                         "ProgramFiles(x86)": str(program_files_x86)}
    command = ["rustc", "-O", "--edition=2021", "-C", f"linker={linker}"]
    compiler_environment["LIB"] = ";".join(str(path) for path in
        (msvc / "lib" / "x64", sdk / "um" / "x64", sdk / "ucrt" / "x64"))
    compiled = subprocess.run([*command, str(fixture_source), "-o", str(fixture)],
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
    ciphertext = internal / "synthetic.dpapi"
    ciphertext.write_bytes(_synthetic_dpapi_ciphertext())
    host_dpapi = subprocess.run([str(fixture), "dpapi", str(ciphertext)], timeout=10, check=False)
    assert host_dpapi.returncode == 0, "host could not decrypt the synthetic DPAPI control"
    with LpacWorker(fixture, ("child", "ignored"), stage_bundle=True) as worker:
        staged_data = worker._folder / "_internal" / "fixture-data.txt"
        assert staged_data.read_text(encoding="utf-8") == "synthetic packaged dependency"
        assert worker.wait(10_000) == 60
    assert not staged_data.exists()
    with LpacWorker(fixture, ("read-bundle", "ignored"), stage_bundle=True) as worker:
        assert worker.wait(10_000) == 0, "LPAC worker could not read its staged dependency"
    assert run("dpapi-bundle", "ignored") == 51  # No staged ciphertext in binary-only mode.
    with LpacWorker(fixture, ("dpapi-bundle", "ignored"), stage_bundle=True) as worker:
        staged_ciphertext = worker._folder / "_internal" / "synthetic.dpapi"
        assert staged_ciphertext.read_bytes() == ciphertext.read_bytes()
        assert worker.wait(10_000) == 50  # Read succeeded; CurrentUser DPAPI unprotect was denied.
    os.link(outside, internal / "linked.txt")
    with pytest.raises(LpacUnavailable, match="safely staged"):
        LpacWorker(fixture, ("child", "ignored"), stage_bundle=True)

    with LpacWorker(fixture, ("read", str(outside)), stage_binary=True,
                    capture_image_mitigations=True) as worker:
        assert worker.image_mitigations is not None
        assert set(worker.image_mitigations) == {
            "prohibit_dynamic_code", "dynamic_code_audit", "microsoft_signed_only",
            "store_signed_only", "signature_mitigation_opt_in", "signature_audit",
            "no_remote_images", "no_low_mandatory_label_images", "prefer_system32_images",
            "image_load_audit",
        }
        assert worker.wait(10_000) == 20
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
