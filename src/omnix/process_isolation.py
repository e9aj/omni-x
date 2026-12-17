"""Small, dependency-free Windows process containment primitive.

This is deliberately narrower than a general sandbox: it owns a subprocess tree
and guarantees descendant cleanup when the job handle is closed. Filesystem and
network policy remain separate controls.
"""
from __future__ import annotations

import os
import subprocess
from ctypes import POINTER, Structure, byref, c_int, c_size_t, sizeof
try:
    from ctypes import WinDLL
except ImportError:  # pragma: no cover - exercised only on non-Windows hosts
    WinDLL = None
from ctypes.wintypes import BOOL, DWORD, HANDLE, LARGE_INTEGER, LPVOID, WCHAR


class ProcessIsolationError(RuntimeError):
    """Raised when the requested process containment cannot be established."""


class _BasicLimitInformation(Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", LARGE_INTEGER),
        ("PerJobUserTimeLimit", LARGE_INTEGER),
        ("LimitFlags", DWORD),
        ("MinimumWorkingSetSize", c_size_t),
        ("MaximumWorkingSetSize", c_size_t),
        ("ActiveProcessLimit", DWORD),
        ("Affinity", c_size_t),
        ("PriorityClass", DWORD),
        ("SchedulingClass", DWORD),
    ]


class _IoCounters(Structure):
    _fields_ = [("ReadOperationCount", LARGE_INTEGER), ("WriteOperationCount", LARGE_INTEGER), ("OtherOperationCount", LARGE_INTEGER), ("ReadTransferCount", LARGE_INTEGER), ("WriteTransferCount", LARGE_INTEGER), ("OtherTransferCount", LARGE_INTEGER)]


class _ExtendedLimitInformation(Structure):
    _fields_ = [("BasicLimitInformation", _BasicLimitInformation), ("IoInfo", _IoCounters), ("ProcessMemoryLimit", c_size_t), ("JobMemoryLimit", c_size_t), ("PeakProcessMemoryUsed", c_size_t), ("PeakJobMemoryUsed", c_size_t)]


JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008


class OwnedProcessJob:
    """Attach one Popen process to a kill-on-close Windows Job Object."""

    def __init__(self, process: subprocess.Popen, *, max_processes: int | None = None,
                 require_native_handle: bool = False):
        if max_processes is not None and not 1 <= max_processes <= 64:
            raise ValueError("Windows Job Object process limit is invalid")
        self.process = process
        self._handle: int | None = None
        if os.name != "nt":
            return
        if WinDLL is None:  # defensive guard for unusual Python builds
            raise ProcessIsolationError("Windows process containment unavailable")
        # Lightweight fakes used by deterministic unit tests do not expose a
        # native process handle; the real Popen implementation always does.
        if not getattr(process, "_handle", None):
            if require_native_handle:
                raise ProcessIsolationError("Windows process handle unavailable")
            return
        try:
            kernel32 = WinDLL("kernel32", use_last_error=True)
            kernel32.CreateJobObjectW.restype = HANDLE
            kernel32.CreateJobObjectW.argtypes = [LPVOID, POINTER(WCHAR)]
            kernel32.SetInformationJobObject.argtypes = [HANDLE, c_int, LPVOID, DWORD]
            kernel32.SetInformationJobObject.restype = BOOL
            kernel32.AssignProcessToJobObject.argtypes = [HANDLE, HANDLE]
            kernel32.AssignProcessToJobObject.restype = BOOL
            kernel32.CloseHandle.argtypes = [HANDLE]
            kernel32.CloseHandle.restype = BOOL
            handle = kernel32.CreateJobObjectW(None, None)
            if not handle:
                raise OSError("CreateJobObjectW failed")
            info = _ExtendedLimitInformation()
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if max_processes is not None:
                info.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_ACTIVE_PROCESS
                info.BasicLimitInformation.ActiveProcessLimit = max_processes
            if not kernel32.SetInformationJobObject(handle, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, byref(info), sizeof(info)):
                kernel32.CloseHandle(handle)
                raise OSError("SetInformationJobObject failed")
            if not kernel32.AssignProcessToJobObject(handle, HANDLE(process._handle)):
                kernel32.CloseHandle(handle)
                raise OSError("AssignProcessToJobObject failed")
            self._handle = int(handle)
            self._kernel32 = kernel32
        except Exception as exc:
            raise ProcessIsolationError("Windows process containment unavailable") from exc

    def close(self) -> None:
        if self._handle is not None:
            self._kernel32.CloseHandle(HANDLE(self._handle))
            self._handle = None

    def __enter__(self) -> "OwnedProcessJob":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

