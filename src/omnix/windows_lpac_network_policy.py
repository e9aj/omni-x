"""Read-only verification that an owned LPAC SID has no loopback exemption."""
from __future__ import annotations

import ctypes
from ctypes import POINTER, c_void_p, wintypes

_MAX_EXEMPT_SIDS = 4096
_LOAD_LIBRARY_SEARCH_SYSTEM32 = 0x00000800


class _SidAndAttributes(ctypes.Structure):
    _fields_ = [("Sid", c_void_p), ("Attributes", wintypes.DWORD)]


def _load_firewall_config():
    # Never search the working directory or PATH for the system library.
    library = ctypes.WinDLL("FirewallAPI.dll", winmode=_LOAD_LIBRARY_SEARCH_SYSTEM32, use_last_error=True)
    query = library.NetworkIsolationGetAppContainerConfig
    query.argtypes = [POINTER(wintypes.DWORD), POINTER(POINTER(_SidAndAttributes))]
    query.restype = wintypes.DWORD
    return library, query


def verify_no_loopback_exemption(expected_sid, kernel, advapi) -> None:
    """Reject an exempt SID or unavailable configuration. Never change policy."""
    if not expected_sid or not advapi.IsValidSid(expected_sid):
        raise RuntimeError("worker network policy is unavailable")
    heap = kernel.GetProcessHeap()
    if not heap:
        raise RuntimeError("worker network policy is unavailable")
    library, query = _load_firewall_config()
    count = wintypes.DWORD()
    entries = POINTER(_SidAndAttributes)()
    cleanup_failed = False
    def release(pointer):
        nonlocal cleanup_failed
        try:
            if not kernel.HeapFree(heap, 0, pointer):
                cleanup_failed = True
        except Exception:
            cleanup_failed = True
    try:
        status = query(ctypes.byref(count), ctypes.byref(entries))
        if status != 0 or count.value > _MAX_EXEMPT_SIDS or (count.value and not entries):
            raise RuntimeError("worker network policy is unavailable")
        for index in range(count.value):
            sid = entries[index].Sid
            if not sid or not advapi.IsValidSid(sid):
                raise RuntimeError("worker network policy is unavailable")
            if advapi.EqualSid(expected_sid, sid):
                raise RuntimeError("worker loopback is exempt")
    finally:
        # The API allocates each SID and the array on the process heap.
        # An out-of-range count is never dereferenced.
        if entries:
            if count.value <= _MAX_EXEMPT_SIDS:
                for index in range(count.value):
                    sid = entries[index].Sid
                    if sid:
                        release(c_void_p(sid))
            release(ctypes.cast(entries, c_void_p))
        if cleanup_failed:
            raise RuntimeError("worker network policy cleanup failed")
