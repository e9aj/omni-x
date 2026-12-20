"""Fail-closed Windows LPAC process launcher for future product workers.

This module is deliberately not wired into provider or tool execution yet. A
worker may be enabled only after its own filesystem, network, process and
credential regression tests pass in the packaged product. See Microsoft's
"Launch an AppContainer" and UpdateProcThreadAttribute documentation.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import stat
import subprocess
import uuid
from ctypes import POINTER, Structure, byref, c_size_t, c_uint32, c_void_p, create_string_buffer, create_unicode_buffer, sizeof
from ctypes import wintypes
from pathlib import Path
from typing import Callable

from .brain import _windows_open_pinned_regular_file
from .native_browser import _windows_final_path
from .process_isolation import _ExtendedLimitInformation


class LpacUnavailable(RuntimeError):
    """The requested Windows isolation could not be proved before execution."""


# Change only after packaged product workers pass the full Windows boundary
# regression suite. This is deliberately not an environment or user setting.
PRODUCT_LPAC_RUNTIME_VERIFIED = False


class ImmutableRuntimeError(LpacUnavailable):
    """A fixed diagnostic category, with no paths or native error text."""

    CATEGORIES = frozenset({"profile", "directory", "staging", "launch", "access", "network_boundary",
                            "cleanup", "worker_boot", "native_compile", "host_control", "native_boundary",
                            "token_boundary", "credential_boundary"})

    def __init__(self, category: str):
        if category not in self.CATEGORIES:
            raise ValueError("invalid immutable runtime diagnostic category")
        self.category = category
        super().__init__(category)


_CREATE_SUSPENDED = 0x00000004
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_CREATE_NO_WINDOW = 0x08000000
_SECURITY_CAPABILITIES = 0x00020009
_HANDLE_LIST = 0x00020002
_ALL_APPLICATION_PACKAGES_POLICY = 0x0002000F
_KILL_ON_JOB_CLOSE = 0x00002000
_ACTIVE_PROCESS_LIMIT = 0x00000008
_TOKEN_QUERY = 0x0008
_TOKEN_DUPLICATE = 0x0002
_WAIT_OBJECT_0 = 0
_WAIT_TIMEOUT = 0x102


def _read_image_mitigations(kernel, process: int) -> dict[str, bool]:
    """Read fixed policy bits from the actual suspended worker, never set them."""
    def flags(policy: int, name: str) -> int:
        value = wintypes.DWORD()
        if not kernel.GetProcessMitigationPolicy(process, policy, byref(value), sizeof(value)):
            # A policy name and numeric Win32 code identify the failing query
            # without exposing a profile path, process arguments or handles.
            last_error = getattr(ctypes, "get_last_error", None)
            code = last_error() if callable(last_error) else 0
            raise LpacUnavailable(
                f"suspended worker {name} mitigation policy is unavailable "
                f"(Windows error {code})"
            )
        return value.value

    # PROCESS_MITIGATION_POLICY values from winnt.h: DynamicCode=2,
    # Signature=8 and ImageLoad=10. Each policy is one documented DWORD.
    dynamic, signature, image = flags(2, "dynamic_code"), flags(8, "signature"), flags(10, "image_load")
    return {
        "prohibit_dynamic_code": bool(dynamic & 0x1),
        "dynamic_code_audit": bool(dynamic & 0x8),
        "microsoft_signed_only": bool(signature & 0x1),
        "store_signed_only": bool(signature & 0x2),
        "signature_mitigation_opt_in": bool(signature & 0x4),
        "signature_audit": bool(signature & 0x18),
        "no_remote_images": bool(image & 0x1),
        "no_low_mandatory_label_images": bool(image & 0x2),
        "prefer_system32_images": bool(image & 0x4),
        "image_load_audit": bool(image & 0x18),
    }


class _SecurityCapabilities(Structure):
    _fields_ = [("AppContainerSid", c_void_p), ("Capabilities", c_void_p),
                ("CapabilityCount", wintypes.DWORD), ("Reserved", wintypes.DWORD)]


class _StartupInfo(Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", c_void_p), ("lpDesktop", c_void_p),
                ("lpTitle", c_void_p), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
                ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD),
                ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
                ("lpReserved2", c_void_p), ("hStdInput", c_void_p),
                ("hStdOutput", c_void_p), ("hStdError", c_void_p)]


class _StartupInfoEx(Structure):
    _fields_ = [("StartupInfo", _StartupInfo), ("lpAttributeList", c_void_p)]


class _ProcessInformation(Structure):
    _fields_ = [("hProcess", c_void_p), ("hThread", c_void_p),
                ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]


class _GenericMapping(Structure):
    _fields_ = [("GenericRead", wintypes.DWORD), ("GenericWrite", wintypes.DWORD),
                ("GenericExecute", wintypes.DWORD), ("GenericAll", wintypes.DWORD)]


def _native():
    if os.name != "nt" or not hasattr(ctypes, "WinDLL"):
        raise LpacUnavailable("Windows LPAC is unavailable on this platform")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    userenv = ctypes.WinDLL("userenv", use_last_error=True)
    ole32 = ctypes.WinDLL("ole32", use_last_error=True)

    def bind(dll, name, result, *arguments):
        method = getattr(dll, name)
        method.restype = result
        method.argtypes = list(arguments)
        return method

    bind(userenv, "CreateAppContainerProfile", wintypes.LONG, wintypes.LPCWSTR, wintypes.LPCWSTR,
         wintypes.LPCWSTR, c_void_p, wintypes.DWORD, POINTER(c_void_p))
    bind(userenv, "DeleteAppContainerProfile", wintypes.LONG, wintypes.LPCWSTR)
    bind(userenv, "GetAppContainerFolderPath", wintypes.LONG, wintypes.LPCWSTR, POINTER(c_void_p))
    bind(advapi, "ConvertSidToStringSidW", wintypes.BOOL, c_void_p, POINTER(c_void_p))
    bind(advapi, "FreeSid", c_void_p, c_void_p)
    bind(advapi, "EqualSid", wintypes.BOOL, c_void_p, c_void_p)
    bind(advapi, "IsValidSid", wintypes.BOOL, c_void_p)
    bind(advapi, "OpenProcessToken", wintypes.BOOL, c_void_p, wintypes.DWORD, POINTER(c_void_p))
    bind(advapi, "GetTokenInformation", wintypes.BOOL, c_void_p, wintypes.DWORD, c_void_p,
         wintypes.DWORD, POINTER(wintypes.DWORD))
    bind(advapi, "DuplicateToken", wintypes.BOOL, c_void_p, wintypes.DWORD, POINTER(c_void_p))
    bind(advapi, "ConvertStringSecurityDescriptorToSecurityDescriptorW", wintypes.BOOL,
         wintypes.LPCWSTR, wintypes.DWORD, POINTER(c_void_p), POINTER(wintypes.DWORD))
    bind(advapi, "AccessCheck", wintypes.BOOL, c_void_p, c_void_p, wintypes.DWORD,
         POINTER(_GenericMapping), c_void_p, POINTER(wintypes.DWORD),
         POINTER(wintypes.DWORD), POINTER(wintypes.BOOL))
    bind(kernel, "LocalFree", c_void_p, c_void_p)
    bind(kernel, "GetProcessHeap", c_void_p)
    bind(kernel, "HeapFree", wintypes.BOOL, c_void_p, wintypes.DWORD, c_void_p)
    bind(ole32, "CoTaskMemFree", None, c_void_p)
    bind(kernel, "CloseHandle", wintypes.BOOL, c_void_p)
    bind(kernel, "GetSystemWindowsDirectoryW", wintypes.UINT, wintypes.LPWSTR, wintypes.UINT)
    bind(kernel, "GetSystemDirectoryW", wintypes.UINT, wintypes.LPWSTR, wintypes.UINT)
    bind(kernel, "GetHandleInformation", wintypes.BOOL, c_void_p, POINTER(wintypes.DWORD))
    bind(kernel, "GetFileType", wintypes.DWORD, c_void_p)
    bind(kernel, "InitializeProcThreadAttributeList", wintypes.BOOL, c_void_p,
         wintypes.DWORD, wintypes.DWORD, POINTER(c_size_t))
    bind(kernel, "UpdateProcThreadAttribute", wintypes.BOOL, c_void_p, wintypes.DWORD,
         c_size_t, c_void_p, c_size_t, c_void_p, c_void_p)
    bind(kernel, "DeleteProcThreadAttributeList", None, c_void_p)
    bind(kernel, "CreateProcessW", wintypes.BOOL, wintypes.LPCWSTR, c_void_p, c_void_p,
         c_void_p, wintypes.BOOL, wintypes.DWORD, c_void_p, wintypes.LPCWSTR,
         POINTER(_StartupInfoEx), POINTER(_ProcessInformation))
    bind(kernel, "CreateJobObjectW", c_void_p, c_void_p, wintypes.LPCWSTR)
    bind(kernel, "SetInformationJobObject", wintypes.BOOL, c_void_p, wintypes.DWORD,
         c_void_p, wintypes.DWORD)
    bind(kernel, "QueryInformationJobObject", wintypes.BOOL, c_void_p, wintypes.DWORD,
         c_void_p, wintypes.DWORD, POINTER(wintypes.DWORD))
    bind(kernel, "AssignProcessToJobObject", wintypes.BOOL, c_void_p, c_void_p)
    bind(kernel, "IsProcessInJob", wintypes.BOOL, c_void_p, c_void_p, POINTER(wintypes.BOOL))
    bind(kernel, "ResumeThread", wintypes.DWORD, c_void_p)
    bind(kernel, "TerminateProcess", wintypes.BOOL, c_void_p, wintypes.DWORD)
    bind(kernel, "WaitForSingleObject", wintypes.DWORD, c_void_p, wintypes.DWORD)
    bind(kernel, "GetExitCodeProcess", wintypes.BOOL, c_void_p, POINTER(wintypes.DWORD))
    bind(kernel, "GetProcessMitigationPolicy", wintypes.BOOL, c_void_p, wintypes.DWORD,
         c_void_p, c_size_t)
    return kernel, advapi, userenv, ole32


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise LpacUnavailable(message)


def _system_directories(kernel) -> tuple[Path, Path]:
    """Resolve OS-owned directories without trusting inherited environment values."""
    def directory(api) -> Path:
        buffer = create_unicode_buffer(32768)
        length = api(buffer, len(buffer))
        _require(0 < length < len(buffer) and len(buffer.value) == length,
                 "Windows system directory is unavailable")
        value = buffer.value
        _require(not any(char in value for char in "\x00\r\n;"),
                 "Windows system directory is invalid")
        path = Path(value)
        try:
            _require(path.is_absolute() and path.resolve(strict=True) == path and path.is_dir(),
                     "Windows system directory is invalid")
        except OSError:
            raise LpacUnavailable("Windows system directory is unavailable") from None
        return path

    windows = directory(kernel.GetSystemWindowsDirectoryW)
    system = directory(kernel.GetSystemDirectoryW)
    _require(system.parent == windows, "Windows system directory is invalid")
    return windows, system


def _verify_no_capabilities(advapi, token) -> None:
    """Reject any capability SID, including disabled entries, before resuming."""
    size = wintypes.DWORD()
    advapi.GetTokenInformation(token, 30, None, 0, byref(size))  # TokenCapabilities
    _require(4 <= size.value <= 65536, "worker capability information is unavailable")
    buffer = create_string_buffer(size.value)
    _require(bool(advapi.GetTokenInformation(token, 30, buffer, len(buffer), byref(size))),
             "worker capability information could not be read")
    # TOKEN_GROUPS starts with the DWORD GroupCount on both architectures.
    _require(c_uint32.from_buffer(buffer).value == 0, "worker has unexpected capabilities")


def _verify_job_limits(kernel, job) -> None:
    """Read back the exact limits before permitting the suspended worker to run."""
    limits = _ExtendedLimitInformation()
    returned = wintypes.DWORD()
    _require(bool(kernel.QueryInformationJobObject(job, 9, byref(limits), sizeof(limits), byref(returned))),
             "worker Job Object limits could not be read")
    basic = limits.BasicLimitInformation
    _require(basic.LimitFlags == (_KILL_ON_JOB_CLOSE | _ACTIVE_PROCESS_LIMIT) and basic.ActiveProcessLimit == 1,
             "worker Job Object limits differ from the required policy")


def _verified_lpac_token(kernel, advapi, process: int, expected_sid: int) -> None:
    """Require exact AppContainer SID and denial by ALL APPLICATION PACKAGES.

    The Win32 TokenIsLessPrivilegedAppContainer query has no documented output
    contract across supported builds. AccessCheck against a synthetic DACL
    tests the defining LPAC access-control distinction using documented APIs.
    """
    token = c_void_p()
    _require(bool(advapi.OpenProcessToken(process, _TOKEN_QUERY | _TOKEN_DUPLICATE, byref(token))),
             "suspended worker token could not be opened")
    duplicate = c_void_p()
    descriptor = c_void_p()
    try:
        is_container = wintypes.DWORD()
        returned = wintypes.DWORD()
        _require(bool(advapi.GetTokenInformation(token, 29, byref(is_container), sizeof(is_container), byref(returned)))
                 and is_container.value == 1, "worker is not an AppContainer")
        advapi.GetTokenInformation(token, 31, None, 0, byref(returned))
        _require(sizeof(c_void_p) <= returned.value <= 4096, "worker AppContainer SID is unavailable")
        sid_buffer = create_string_buffer(returned.value)
        _require(bool(advapi.GetTokenInformation(token, 31, sid_buffer, len(sid_buffer), byref(returned))),
                 "worker AppContainer SID could not be read")
        actual_sid = c_void_p.from_buffer(sid_buffer).value
        _require(bool(actual_sid) and bool(advapi.EqualSid(actual_sid, expected_sid)),
                 "worker AppContainer SID differs from its owned profile")
        _verify_no_capabilities(advapi, token)

        _require(bool(advapi.DuplicateToken(token, 2, byref(duplicate))),
                 "worker token could not be checked")
        # S-1-15-2-1 is ALL APPLICATION PACKAGES. An ordinary AppContainer can
        # use this sole grant; an LPAC cannot. No real filesystem ACL is touched.
        _require(bool(advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            "O:SYG:SYD:(A;;0x1;;;S-1-15-2-1)", 1, byref(descriptor), None)),
            "synthetic LPAC access descriptor could not be built")
        mapping = _GenericMapping(1, 2, 4, 7)
        privileges = create_string_buffer(1024)
        privilege_length = wintypes.DWORD(len(privileges))
        granted = wintypes.DWORD()
        access = wintypes.BOOL()
        checked = advapi.AccessCheck(descriptor, duplicate, 1, byref(mapping), privileges,
                                     byref(privilege_length), byref(granted), byref(access))
        if not checked:
            raise LpacUnavailable(f"worker LPAC access policy could not be checked (Windows error {ctypes.get_last_error()})")
        _require(not access.value and not granted.value,
                 "worker retained ALL APPLICATION PACKAGES access")
    finally:
        if descriptor:
            kernel.LocalFree(descriptor)
        if duplicate:
            kernel.CloseHandle(duplicate)
        kernel.CloseHandle(token)


class LpacWorker:
    """Own one suspended, verified LPAC worker and its disposable profile."""

    def __init__(self, application: str | Path, arguments: tuple[str, ...] = (),
                 *, ipc_handles: tuple[int, int, int] | None = None,
                 stage_binary: bool = False, stage_bundle: bool = False,
                 parent_watch: bool = False,
                 immutable_runtime: bool = False,
                 product_runtime: bool = False,
                 capture_image_mitigations: bool = False,
                 capture_token_boundaries: bool = False,
                 diagnostic_attach: Callable[[int, int], None] | None = None):
        if (type(product_runtime) is not bool or product_runtime and
                (PRODUCT_LPAC_RUNTIME_VERIFIED is not True or not stage_bundle or immutable_runtime
                 or diagnostic_attach is not None)):
            raise LpacUnavailable("verified protected product runtime is unavailable")
        if (type(capture_token_boundaries) is not bool or
                capture_token_boundaries and immutable_runtime is not True):
            raise ValueError("token boundary capture requires the hosted immutable diagnostic")
        if os.name != "nt":
            raise LpacUnavailable("Windows LPAC is unavailable on this platform")
        executable = Path(application)
        if (not executable.is_absolute() or executable.suffix.lower() != ".exe"
                or not executable.is_file() or executable.resolve(strict=True) != executable):
            raise ValueError("LPAC worker executable must be an exact local EXE path")
        if (not isinstance(arguments, tuple) or len(arguments) > 32
                or any(not isinstance(arg, str) or len(arg) > 4096 or any(ch in arg for ch in "\x00\r\n")
                       for arg in arguments)):
            raise ValueError("LPAC worker arguments are invalid")
        if ipc_handles is not None and (not isinstance(ipc_handles, tuple) or len(ipc_handles) != 3
                                        or any(not isinstance(handle, int) or isinstance(handle, bool) or handle <= 0
                                               for handle in ipc_handles)
                                        or len(set(ipc_handles)) != 3):
            raise ValueError("LPAC worker requires three distinct explicit IPC pipe handles")
        if type(stage_binary) is not bool or type(stage_bundle) is not bool or stage_binary and stage_bundle:
            raise ValueError("choose one LPAC staging mode")
        if type(parent_watch) is not bool or parent_watch and (not stage_bundle or ipc_handles is None):
            raise ValueError("LPAC parent watch requires a staged bundle and explicit IPC")
        if type(capture_image_mitigations) is not bool:
            raise ValueError("LPAC mitigation diagnostic selection is invalid")
        if (type(immutable_runtime) is not bool or immutable_runtime and
                (not stage_bundle or os.environ.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC") != "1"
                 or os.environ.get("GITHUB_ACTIONS") != "true"
                 or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted")):
            raise ValueError("immutable runtime staging requires the hosted diagnostic gate")
        if diagnostic_attach is not None and (not callable(diagnostic_attach) or not stage_bundle
                                              or os.environ.get("OMNIX_LPAC_LOADER_DIAGNOSTIC") != "1"):
            raise ValueError("LPAC diagnostic attach requires the explicit packaged test gate")

        verified_inventory = None
        if product_runtime:
            # The release pin must be compiled into the host independently of
            # the untrusted bundle. No pin is currently provisioned.
            from .worker_bundle_attestation import PRODUCT_WORKER_SIGNING_KEY_SHA256, prepare_worker_staging
            if not PRODUCT_WORKER_SIGNING_KEY_SHA256 or executable.name != "omnix-isolated-worker.exe":
                raise LpacUnavailable("protected product worker signing identity is unavailable")
            try:
                verified_inventory = prepare_worker_staging(executable.parent,
                    executable.parent.parent / "isolated-worker-attestation", PRODUCT_WORKER_SIGNING_KEY_SHA256)
            except (OSError, ValueError, RuntimeError):
                raise LpacUnavailable("protected product worker identity could not be verified") from None

        self._kernel, self._advapi, self._userenv, self._ole32 = _native()
        self._name = "OMNIX-Worker-" + uuid.uuid4().hex
        self._sid = c_void_p()
        self._job = c_void_p()
        self._process = _ProcessInformation()
        self._closed = False
        self._profile_created = False
        self._capture_image_mitigations = capture_image_mitigations
        # Product workers must pass the same suspended-token checks even when
        # diagnostic evidence capture was not requested.
        self._product_runtime = product_runtime
        self._capture_token_boundaries = capture_token_boundaries or product_runtime
        self._diagnostic_attach = diagnostic_attach
        self._parent_watch = parent_watch
        # This value is meaningful only in the owned child's handle table.
        self.parent_watch_handle: int | None = None
        self.image_mitigations: dict[str, bool] | None = None
        self.token_boundaries: tuple[str, ...] | None = None
        self._staged_executable: Path | None = None
        self._runtime_stage_root: Path | None = None
        self._staged_files: list[Path] = []
        self._staged_directories: list[Path] = []
        self._verified_inventory = verified_inventory
        self.pid: int | None = None
        phase = "profile"
        try:
            self._create_profile()
            self._stage_root = self._folder
            if immutable_runtime or product_runtime:
                from .windows_lpac_runtime_stage import create_runtime_directory
                phase = "directory"
                self._runtime_stage_root = create_runtime_directory(
                    self._folder.parents[2], self._kernel, self._advapi, self._sid)
                self._stage_root = self._runtime_stage_root
            phase = "staging"
            if stage_binary or stage_bundle:
                self._staged_executable = self._stage_root / executable.name
                self._stage_file(executable, self._staged_executable)
            if stage_bundle:
                self._stage_onedir(executable.parent / "_internal")
            phase = "launch"
            self._launch(str(self._staged_executable or executable), arguments, ipc_handles)
        except BaseException as exc:
            try:
                self.close()
            except LpacUnavailable as cleanup_error:
                if immutable_runtime and isinstance(exc, Exception):
                    raise ImmutableRuntimeError("cleanup") from None
                exc.add_note(f"LPAC launch cleanup was unverified: {cleanup_error}")
            if immutable_runtime and isinstance(exc, Exception):
                if isinstance(exc, ImmutableRuntimeError):
                    raise exc from None
                raise ImmutableRuntimeError(phase) from None
            if product_runtime and isinstance(exc, Exception):
                # Preserve only fixed diagnostic categories from the preflight.
                # Native messages and paths remain suppressed.
                if isinstance(exc, ImmutableRuntimeError):
                    raise exc from None
                raise LpacUnavailable("protected product runtime could not be verified") from None
            raise

    def _create_profile(self) -> None:
        hr = self._userenv.CreateAppContainerProfile(self._name, self._name,
            "OMNI-X isolated worker", None, 0, byref(self._sid))
        self._profile_created = hr == 0
        _require(self._profile_created and bool(self._sid), "Windows LPAC profile could not be created")
        sid_text = c_void_p()
        folder_ptr = c_void_p()
        try:
            _require(bool(self._advapi.ConvertSidToStringSidW(self._sid, byref(sid_text))),
                     "Windows LPAC profile SID could not be read")
            sid = ctypes.wstring_at(sid_text)
            _require(self._userenv.GetAppContainerFolderPath(sid, byref(folder_ptr)) == 0
                     and bool(folder_ptr), "Windows LPAC profile folder is unavailable")
            self._folder = Path(ctypes.wstring_at(folder_ptr))
            _require(self._folder.is_dir(), "Windows LPAC profile folder is unavailable")
            _require(self._folder.name.lower() == "ac"
                     and self._folder.parent.name.lower() == self._name.lower(),
                     "Windows LPAC profile folder did not match its disposable identity")
        finally:
            if sid_text:
                self._kernel.LocalFree(sid_text)
            if folder_ptr:
                self._ole32.CoTaskMemFree(folder_ptr)

    @staticmethod
    def _safe_bundle_file(path: Path, *, directory: bool = False) -> os.stat_result:
        try:
            info = path.lstat()
        except OSError as exc:
            raise LpacUnavailable("LPAC bundle entry is unavailable") from exc
        expected = stat.S_ISDIR if directory else stat.S_ISREG
        _require(expected(info.st_mode) and not stat.S_ISLNK(info.st_mode)
                 and not bool(getattr(info, "st_file_attributes", 0) & 0x400)
                 and path.resolve(strict=True) == path,
                 "LPAC bundle contains a redirected or unsupported entry")
        return info

    def _stage_file(self, source_path: Path, destination: Path) -> None:
        info = self._safe_bundle_file(source_path)
        _require(info.st_size <= 400_000_000, "LPAC bundle file exceeds its size limit")
        inventory = getattr(self, "_verified_inventory", None)
        relative = destination.relative_to(self._stage_root).as_posix() if inventory is not None else None
        if inventory is not None:
            _require(relative in inventory and inventory[relative][0] == info.st_size,
                     "LPAC bundle file is absent from its signed inventory")
        try:
            with os.fdopen(_windows_open_pinned_regular_file(source_path, deny_write_sharing=True), "rb") as source, destination.open("xb") as staged:
                self._staged_files.append(destination)
                _require(_windows_final_path(source) == source_path,
                         "LPAC bundle file resolved outside its selected path")
                digest = hashlib.sha256()
                copied = 0
                while chunk := source.read(1024 * 1024):
                    copied += len(chunk)
                    _require(copied <= info.st_size and copied <= 400_000_000,
                             "LPAC bundle file changed or exceeded its size limit")
                    digest.update(chunk)
                    staged.write(chunk)
                _require(copied == info.st_size, "LPAC bundle file changed during staging")
                if inventory is not None:
                    from .worker_bundle_attestation import verify_staged_identity
                    verify_staged_identity(inventory, relative, copied, digest.digest())
            with destination.open("rb") as staged:
                _require(hashlib.file_digest(staged, "sha256").digest() == digest.digest(),
                         "staged LPAC worker content differs from its selected source")
        except (OSError, ValueError) as exc:
            raise LpacUnavailable("LPAC bundle entry could not be safely staged") from exc
        _require(self._safe_bundle_file(source_path).st_size == info.st_size,
                 "LPAC bundle source changed during staging")

    def _stage_onedir(self, source_root: Path) -> None:
        self._safe_bundle_file(source_root, directory=True)
        directories = [(source_root, Path("_internal"), 0)]
        files: list[tuple[Path, Path]] = []
        total_bytes = 0
        while directories:
            current, relative, depth = directories.pop()
            _require(depth <= 12 and len(self._staged_directories) + len(directories) <= 500,
                     "LPAC bundle directory limit exceeded")
            self._safe_bundle_file(current, directory=True)
            target_directory = self._stage_root / relative
            target_directory.mkdir()
            self._staged_directories.append(target_directory)
            with os.scandir(current) as entries:
                children = sorted(entries, key=lambda item: item.name)
            _require(len(children) <= 2000, "LPAC bundle directory entry limit exceeded")
            for entry in children:
                path = Path(entry.path)
                if entry.is_dir(follow_symlinks=False):
                    self._safe_bundle_file(path, directory=True)
                    directories.append((path, relative / entry.name, depth + 1))
                else:
                    info = self._safe_bundle_file(path)
                    total_bytes += info.st_size
                    _require(len(files) < 2000 and total_bytes <= 750_000_000,
                             "LPAC bundle file count or total size limit exceeded")
                    files.append((path, relative / entry.name))
        for source_path, relative in files:
            self._stage_file(source_path, self._stage_root / relative)
        if getattr(self, "_verified_inventory", None) is not None:
            staged = {path.relative_to(self._stage_root).as_posix() for path in self._staged_files}
            _require(staged == set(self._verified_inventory), "LPAC signed bundle staging is incomplete")

    def _contain_suspended_process(self) -> None:
        kernel = self._kernel
        self._job = kernel.CreateJobObjectW(None, None)
        _require(bool(self._job), "owned LPAC Job Object could not be created")
        limits = _ExtendedLimitInformation()
        limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE | _ACTIVE_PROCESS_LIMIT
        limits.BasicLimitInformation.ActiveProcessLimit = 1
        _require(bool(kernel.SetInformationJobObject(self._job, 9, byref(limits), sizeof(limits)))
                 and bool(kernel.AssignProcessToJobObject(self._job, self._process.hProcess)),
                 "LPAC worker could not be placed in its one-process Job Object")
        _verify_job_limits(kernel, self._job)
        in_job = wintypes.BOOL()
        _require(bool(kernel.IsProcessInJob(self._process.hProcess, self._job, byref(in_job)))
                 and bool(in_job.value), "LPAC worker Job Object membership is unverified")

    def _launch(self, application: str, arguments: tuple[str, ...], ipc_handles: tuple[int, int, int] | None) -> None:
        kernel = self._kernel
        if ipc_handles is not None:
            for handle in ipc_handles:
                flags = wintypes.DWORD()
                _require(bool(kernel.GetHandleInformation(handle, byref(flags))) and bool(flags.value & 1)
                         and kernel.GetFileType(handle) == 3,
                         "LPAC IPC handles must be inheritable pipe handles")
        attr_count = 3 if ipc_handles is not None else 2
        attr_size = c_size_t()
        kernel.InitializeProcThreadAttributeList(None, attr_count, 0, byref(attr_size))
        _require(bool(attr_size.value), "Windows process attributes are unavailable")
        attr_storage = create_string_buffer(attr_size.value)
        _require(bool(kernel.InitializeProcThreadAttributeList(attr_storage, attr_count, 0, byref(attr_size))),
                 "Windows process attributes could not be initialised")
        try:
            capabilities = _SecurityCapabilities(self._sid, None, 0, 0)
            policy = wintypes.DWORD(1)  # PROCESS_CREATION_ALL_APPLICATION_PACKAGES_OPT_OUT
            _require(bool(kernel.UpdateProcThreadAttribute(attr_storage, 0, _SECURITY_CAPABILITIES,
                byref(capabilities), sizeof(capabilities), None, None)), "AppContainer policy is unavailable")
            _require(bool(kernel.UpdateProcThreadAttribute(attr_storage, 0, _ALL_APPLICATION_PACKAGES_POLICY,
                byref(policy), sizeof(policy), None, None)), "LPAC opt-out policy is unavailable")
            handle_list = None
            if ipc_handles is not None:
                handle_list = (c_void_p * 3)(*ipc_handles)
                _require(bool(kernel.UpdateProcThreadAttribute(attr_storage, 0, _HANDLE_LIST,
                    handle_list, sizeof(handle_list), None, None)), "explicit IPC handle list is unavailable")

            startup = _StartupInfoEx()
            startup.StartupInfo.cb = sizeof(startup)
            startup.lpAttributeList = ctypes.cast(attr_storage, c_void_p)
            if ipc_handles is not None:
                startup.StartupInfo.dwFlags = 0x00000100  # STARTF_USESTDHANDLES
                startup.StartupInfo.hStdInput, startup.StartupInfo.hStdOutput, startup.StartupInfo.hStdError = ipc_handles
            # Inherited environment variables are not authority for locating
            # system code. Use the kernel's system directories for the child's
            # minimal environment, even if the host environment was altered.
            system_root, system_directory = _system_directories(kernel)
            # Windows derives the child's AC and Temp paths from the *host*
            # LOCALAPPDATA. Passing the already-rerouted AC path nests a second
            # Packages/<profile>/AC below it and makes staged files invisible.
            # Use the OS-reported profile root; the parent test process may
            # deliberately override LOCALAPPDATA to protect its own data.
            local_appdata = self._folder.parents[2]
            environment = "\0".join((f"LOCALAPPDATA={local_appdata}", f"PATH={system_directory}",
                                      f"SystemRoot={system_root}", f"TEMP={Path(local_appdata) / 'Temp'}",
                                      f"TMP={Path(local_appdata) / 'Temp'}", f"WINDIR={system_root}", "", ""))
            env_buffer = create_unicode_buffer(environment)
            command = create_unicode_buffer(subprocess.list2cmdline((application, *arguments)))
            flags = _EXTENDED_STARTUPINFO_PRESENT | _CREATE_SUSPENDED | _CREATE_NO_WINDOW | _CREATE_UNICODE_ENVIRONMENT
            # The hosted protected-runtime experiment starts in its verified
            # read/execute-only directory. Avoid resolving activation-context
            # resources relative to the separate writable profile. The normal
            # launcher retains its existing working directory.
            working_directory = self._runtime_stage_root or self._folder
            _require(bool(kernel.CreateProcessW(application, command, None, None, ipc_handles is not None,
                flags, env_buffer, str(working_directory), byref(startup), byref(self._process))),
                "Windows LPAC worker could not be created")
            self.pid = int(self._process.dwProcessId)
            # Contain the suspended process before any impersonation preflight.
            # A fatal identity-restoration failure must also kill the child
            # when the host exits.
            self._contain_suspended_process()
            _verified_lpac_token(kernel, self._advapi, self._process.hProcess, self._sid)
            if self._capture_token_boundaries:
                from .windows_lpac_token_probe import REQUIRED_TOKEN_BOUNDARIES, probe_worker_token
                try:
                    self.token_boundaries = probe_worker_token(self._process.hProcess, kernel, self._advapi, _GenericMapping)
                    _require(self.token_boundaries == REQUIRED_TOKEN_BOUNDARIES,
                             "worker token boundaries are incomplete")
                except Exception:
                    raise ImmutableRuntimeError("token_boundary") from None
                from .windows_lpac_network_policy import verify_no_loopback_exemption
                try:
                    verify_no_loopback_exemption(self._sid, kernel, self._advapi)
                except Exception:
                    raise ImmutableRuntimeError("network_boundary") from None
            if self._product_runtime:
                # A synthetic positive control and denial are required for the
                # exact suspended token. This supplements, and cannot replace,
                # the independent packaged credential-boundary acceptance tests.
                from .windows_lpac_credentials import synthetic_dpapi_denial
                try:
                    _require(synthetic_dpapi_denial(self._process.hProcess) is True,
                             "worker synthetic credential boundary is unverified")
                except Exception:
                    raise ImmutableRuntimeError("credential_boundary") from None
            if self._runtime_stage_root is not None:
                from .windows_lpac_runtime_stage import verify_runtime_access
                try:
                    verify_runtime_access(self._process.hProcess,
                        [self._runtime_stage_root, *self._staged_directories, *self._staged_files],
                        self._runtime_stage_root.parent, kernel, self._advapi, _GenericMapping)
                except Exception:
                    raise ImmutableRuntimeError("access") from None
            if self._parent_watch:
                # Duplicate only query-limited and wait rights into this exact
                # suspended, verified, job-contained child. The handle is not
                # inherited and no host process DACL is changed. The caller
                # must send the child-local value over the explicit IPC pipe.
                from .process_identity import duplicate_parent_watch_handle
                try:
                    self.parent_watch_handle = duplicate_parent_watch_handle(self._process.hProcess)
                except OSError as exc:
                    raise LpacUnavailable("LPAC parent watch handle could not be provided") from exc
            if self._capture_image_mitigations:
                self.image_mitigations = _read_image_mitigations(kernel, self._process.hProcess)
            if self._diagnostic_attach is not None:
                # A disposable test debugger attaches only after the actual
                # LPAC token and one-process Job have been verified. The
                # callback has no production route and cannot change policy.
                self._diagnostic_attach(self.pid, self._process.hProcess)
            _require(kernel.ResumeThread(self._process.hThread) != 0xFFFFFFFF,
                     "verified LPAC worker could not be resumed")
        finally:
            kernel.DeleteProcThreadAttributeList(attr_storage)

    def wait(self, timeout_ms: int) -> int:
        if self._closed or not 1 <= timeout_ms <= 30_000:
            raise ValueError("LPAC worker wait must be bounded")
        result = self._kernel.WaitForSingleObject(self._process.hProcess, timeout_ms)
        if result == _WAIT_TIMEOUT:
            raise TimeoutError("LPAC worker exceeded its bounded deadline")
        _require(result == _WAIT_OBJECT_0, "LPAC worker completion could not be verified")
        code = wintypes.DWORD()
        _require(bool(self._kernel.GetExitCodeProcess(self._process.hProcess, byref(code))),
                 "LPAC worker exit status could not be read")
        return ctypes.c_int32(code.value).value

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.parent_watch_handle = None  # Child exit closes its own handle table.
        kernel = getattr(self, "_kernel", None)
        if kernel is None:
            return
        failures = []
        if self._job:
            if not kernel.CloseHandle(self._job):  # KILL_ON_JOB_CLOSE owns descendants.
                failures.append("owned Job Object did not close")
            self._job = c_void_p()
        if self._process.hProcess:
            if kernel.WaitForSingleObject(self._process.hProcess, 0) != _WAIT_OBJECT_0:
                terminated = bool(kernel.TerminateProcess(self._process.hProcess, 1))
                if kernel.WaitForSingleObject(self._process.hProcess, 5000) != _WAIT_OBJECT_0:
                    failures.append("worker exit was unverified" if terminated else "worker termination was unverified")
        if self._process.hThread:
            if not kernel.CloseHandle(self._process.hThread):
                failures.append("worker thread handle did not close")
        if self._process.hProcess:
            if not kernel.CloseHandle(self._process.hProcess):
                failures.append("worker process handle did not close")
        for staged in reversed(self._staged_files):
            try:
                staged.unlink(missing_ok=True)
            except OSError:
                failures.append("staged worker file could not be removed")
        for directory in reversed(self._staged_directories):
            try:
                directory.rmdir()
            except OSError:
                failures.append("staged worker directory could not be removed")
        if getattr(self, "_runtime_stage_root", None) is not None:
            try:
                self._runtime_stage_root.rmdir()
            except OSError:
                failures.append("protected runtime directory could not be removed")
        if self._sid:
            if self._advapi.FreeSid(self._sid):
                failures.append("AppContainer SID could not be released")
            self._sid = c_void_p()
        if self._profile_created:
            if self._userenv.DeleteAppContainerProfile(self._name) != 0:
                failures.append("disposable AppContainer profile could not be removed")
            self._profile_created = False
        if failures:
            if getattr(self, "_runtime_stage_root", None) is not None:
                raise ImmutableRuntimeError("cleanup")
            raise LpacUnavailable("; ".join(failures))

    def __enter__(self) -> "LpacWorker":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()
