"""Synthetic DPAPI access check for an owned Windows worker token.

This check does not inspect real credentials or establish Credential Manager
isolation. The host must retain its original identity after the check.
"""
from __future__ import annotations

import os


def synthetic_dpapi_denial(process_handle: int) -> bool:
    import ctypes as c
    from ctypes import wintypes as w

    class Blob(c.Structure):
        _fields_ = [("size", w.DWORD), ("data", c.POINTER(c.c_ubyte))]

    crypt = c.WinDLL("crypt32", use_last_error=True, winmode=0x00000800)
    adv = c.WinDLL("advapi32", use_last_error=True, winmode=0x00000800)
    kernel = c.WinDLL("kernel32", use_last_error=True, winmode=0x00000800)
    blob_ptr = c.POINTER(Blob)
    crypt.CryptProtectData.argtypes = [blob_ptr, w.LPCWSTR, blob_ptr, c.c_void_p, c.c_void_p, w.DWORD, blob_ptr]
    crypt.CryptProtectData.restype = w.BOOL
    crypt.CryptUnprotectData.argtypes = [blob_ptr, c.c_void_p, blob_ptr, c.c_void_p, c.c_void_p, w.DWORD, blob_ptr]
    crypt.CryptUnprotectData.restype = w.BOOL
    adv.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, c.POINTER(w.HANDLE)]
    adv.OpenProcessToken.restype = w.BOOL
    adv.DuplicateToken.argtypes = [w.HANDLE, c.c_int, c.POINTER(w.HANDLE)]
    adv.DuplicateToken.restype = w.BOOL
    adv.OpenThreadToken.argtypes = [w.HANDLE, w.DWORD, w.BOOL, c.POINTER(w.HANDLE)]
    adv.OpenThreadToken.restype = w.BOOL
    kernel.GetCurrentThread.argtypes = []
    kernel.GetCurrentThread.restype = w.HANDLE
    adv.ImpersonateLoggedOnUser.argtypes = [w.HANDLE]
    adv.ImpersonateLoggedOnUser.restype = w.BOOL
    adv.RevertToSelf.argtypes = []
    adv.RevertToSelf.restype = w.BOOL
    kernel.LocalFree.argtypes = [c.c_void_p]
    kernel.LocalFree.restype = c.c_void_p
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.CloseHandle.restype = w.BOOL
    token, impersonation = w.HANDLE(), w.HANDLE()
    encrypted = Blob()
    original = (c.c_ubyte * 1)(42)
    source = Blob(1, original)

    def unprotect():
        output = Blob()
        try:
            ok = crypt.CryptUnprotectData(c.byref(encrypted), None, None, None, None, 1, c.byref(output))
            if not ok:
                return None
            return output.size == 1 and bool(output.data) and output.data[0] == 42
        finally:
            if output.data:
                kernel.LocalFree(output.data)

    try:
        # RevertToSelf cannot restore an existing thread impersonation token.
        # Refuse to alter such a thread, and fail closed on an unknown error.
        existing = w.HANDLE()
        if adv.OpenThreadToken(kernel.GetCurrentThread(), 0x0008, True, c.byref(existing)):
            kernel.CloseHandle(existing)
            raise RuntimeError("synthetic DPAPI requires an unimpersonated host thread")
        if c.get_last_error() != 1008:  # ERROR_NO_TOKEN
            raise RuntimeError("synthetic DPAPI host thread identity unavailable")
        # The only protected value is a fixed synthetic byte, with UI forbidden.
        if not crypt.CryptProtectData(c.byref(source), None, None, None, None, 1, c.byref(encrypted)):
            raise RuntimeError("synthetic DPAPI control unavailable")
        if unprotect() is not True:
            raise RuntimeError("synthetic DPAPI host control unavailable")
        if (not adv.OpenProcessToken(process_handle, 0x000A, c.byref(token))
                or not adv.DuplicateToken(token, 2, c.byref(impersonation))):
            raise RuntimeError("synthetic worker token unavailable")
        if not adv.ImpersonateLoggedOnUser(impersonation):
            raise RuntimeError("synthetic worker impersonation unavailable")
        try:
            result = unprotect()
        finally:
            # Continuing under an unexpected identity is unsafe. Terminate the
            # host immediately if Windows cannot restore the original token.
            if not adv.RevertToSelf():
                os._exit(1)
        if unprotect() is not True:
            raise RuntimeError("synthetic DPAPI restored control unavailable")
        return result is None
    finally:
        if impersonation:
            kernel.CloseHandle(impersonation)
        if token:
            kernel.CloseHandle(token)
        if encrypted.data:
            kernel.LocalFree(encrypted.data)

