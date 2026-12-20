"""Small Windows process-identity helper for owned worker supervision."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from functools import lru_cache


def windows_creation_time(handle) -> int:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.FILETIME),
                                       ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME),
                                       ctypes.POINTER(wintypes.FILETIME)]
    kernel.GetProcessTimes.restype = wintypes.BOOL
    created, exited, kernel_time, user_time = (wintypes.FILETIME() for _ in range(4))
    if not kernel.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited),
                                  ctypes.byref(kernel_time), ctypes.byref(user_time)):
        raise OSError("Process identity unavailable")
    return (created.dwHighDateTime << 32) | created.dwLowDateTime


def current_windows_creation_time() -> int:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    return windows_creation_time(kernel.GetCurrentProcess())


@lru_cache(maxsize=1)
def health_process_creation_time() -> int | None:
    """Return a Windows process identity, or leave orphan recovery unavailable."""
    if os.name != "nt":
        return None
    try:
        return current_windows_creation_time()
    except OSError:
        return None


def duplicate_parent_watch_handle(child_process) -> int:
    """Place a non-inheritable, query-and-wait-only handle in an owned child.

    The returned value belongs to the child handle table. Never close it in
    this process. Closing or terminating the child releases it.
    """
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.DuplicateHandle.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE,
                                      ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.DuplicateHandle.restype = wintypes.BOOL
    current = kernel.GetCurrentProcess()
    remote = wintypes.HANDLE()
    # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION; no VM or control rights.
    if not child_process or not kernel.DuplicateHandle(current, current, child_process, ctypes.byref(remote),
                                                       0x00101000, False, 0) or not remote.value:
        raise OSError("Parent watch handle could not be duplicated")
    return remote.value


def verified_windows_parent_watch(handle: int, parent_pid: int, parent_created: int):
    """Validate a child-local parent handle and return its wait/close functions.

    The caller owns the handle only after successful validation.
    """
    if (type(handle) is not int or not 0 < handle < (1 << (ctypes.sizeof(ctypes.c_void_p) * 8)) - 1
            or type(parent_pid) is not int or parent_pid <= 0 or type(parent_created) is not int or parent_created <= 0):
        raise OSError("Parent watch identity is invalid")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetProcessId.argtypes = [wintypes.HANDLE]
    kernel.GetProcessId.restype = wintypes.DWORD
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    if (kernel.GetProcessId(handle) != parent_pid or windows_creation_time(handle) != parent_created
            or kernel.WaitForSingleObject(handle, 0) != 0x102):
        raise OSError("Parent watch identity is unavailable")
    return (lambda: kernel.WaitForSingleObject(handle, 0xFFFFFFFF), lambda: kernel.CloseHandle(handle))
