"""Synthetic access checks for the actual suspended worker token.

No real file, process or credential security descriptor is read or modified.
These checks supplement the native fixture and do not prove network isolation.
"""
from __future__ import annotations

import ctypes
from ctypes import byref, c_void_p, create_string_buffer, wintypes
import re

_RIGHTS = (("file_read", 0x0001), ("file_write", 0x0002),
           ("process_create_thread", 0x0002), ("process_vm_write", 0x0020))
REQUIRED_TOKEN_BOUNDARIES = tuple(name for name, _right in _RIGHTS)


def _verify_fixed_rights(allows, host_token, worker_token) -> tuple[str, ...]:
    """Require a positive host control and a denial for each individual right."""
    for _name, right in _RIGHTS:
        if not allows(host_token, right) or allows(worker_token, right):
            raise RuntimeError("synthetic worker token boundary unverified")
    return REQUIRED_TOKEN_BOUNDARIES


def probe_worker_token(process, kernel, advapi, mapping_type) -> tuple[str, ...]:
    """Check a suspended worker's token against a fresh host-only descriptor."""
    from .windows_lpac_runtime_stage import _host_user_sid

    sid = _host_user_sid(kernel, advapi)
    if not re.fullmatch(r"S-1-5-\d+(?:-\d+)+", sid):
        raise RuntimeError("synthetic host identity unavailable")
    descriptor, host, host_copy, worker, worker_copy = (c_void_p() for _ in range(5))
    get_current = kernel.GetCurrentProcess
    get_current.restype = c_void_p
    get_current.argtypes = []
    try:
        # The descriptor is synthetic and grants only the host user. LPAC
        # requires a separate package grant, which is intentionally absent.
        if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
                f"O:SYG:SYD:P(A;;0x23;;;{sid})", 1, byref(descriptor), None):
            raise RuntimeError("synthetic descriptor unavailable")
        for source, token, duplicate in ((get_current(), host, host_copy), (process, worker, worker_copy)):
            if (not advapi.OpenProcessToken(source, 0x0008 | 0x0002, byref(token))
                    or not advapi.DuplicateToken(token, 2, byref(duplicate))):
                raise RuntimeError("synthetic token control unavailable")

        def allows(token, right):
            mapping = mapping_type(1, 2, 4, 0x23)
            privileges = create_string_buffer(1024)
            size = wintypes.DWORD(len(privileges))
            granted, status = wintypes.DWORD(), wintypes.BOOL()
            if not advapi.AccessCheck(descriptor, token, right, byref(mapping), privileges,
                                      byref(size), byref(granted), byref(status)):
                raise RuntimeError("synthetic access check unavailable")
            return bool(status.value) and (granted.value & right) == right

        return _verify_fixed_rights(allows, host_copy, worker_copy)
    finally:
        for handle in (worker_copy, worker, host_copy, host):
            if handle:
                kernel.CloseHandle(handle)
        if descriptor:
            kernel.LocalFree(descriptor)
