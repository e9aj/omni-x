"""Minimal parent supervision shared by workers without importing provider authority."""
from __future__ import annotations

import os
import threading
import time


class ParentWatchError(RuntimeError):
    """The owned parent could not be verified."""


def watch_parent(parent_pid: int, parent_created: int | None, parent_watch_handle: int | None = None) -> None:
    """Exit this worker if its owning runtime process disappears."""
    if type(parent_pid) is not int or parent_pid <= 0 or os.getppid() != parent_pid:
        raise ParentWatchError("Worker parent is unavailable")
    if parent_watch_handle is not None:
        if os.name != "nt":
            raise ParentWatchError("Worker parent is unavailable")
        from .process_identity import verified_windows_parent_watch
        try:
            wait, close = verified_windows_parent_watch(parent_watch_handle, parent_pid, parent_created)
        except (OSError, ValueError, TypeError):
            raise ParentWatchError("Worker parent is unavailable") from None
        def watch_handle() -> None:
            try:
                wait()
            finally:
                close()
                os._exit(1)
        try:
            threading.Thread(target=watch_handle, name="omnix-parent-watch", daemon=True).start()
        except Exception:
            close()
            raise ParentWatchError("Worker parent is unavailable") from None
        return
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        from .process_identity import windows_creation_time
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        handle = kernel.OpenProcess(0x00101000, False, parent_pid)  # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            raise ParentWatchError("Worker parent is unavailable")
        try:
            if not isinstance(parent_created, int) or windows_creation_time(handle) != parent_created:
                raise ParentWatchError("Worker parent is unavailable")
        except Exception:
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel.CloseHandle(handle)
            raise ParentWatchError("Worker parent is unavailable") from None
        def watch() -> None:
            kernel.WaitForSingleObject(handle, 0xFFFFFFFF)
            os._exit(1)
    else:
        def watch() -> None:
            while os.getppid() == parent_pid:
                time.sleep(0.2)
            os._exit(1)
    try:
        threading.Thread(target=watch, name="omnix-parent-watch", daemon=True).start()
    except Exception:
        if os.name == "nt":
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel.CloseHandle(handle)
        raise ParentWatchError("Worker parent is unavailable") from None
