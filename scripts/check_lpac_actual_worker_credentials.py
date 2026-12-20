"""Hosted-only synthetic DPAPI check against an owned packaged worker token.

This checks thread impersonation of the actual worker token. It does not prove
Credential Manager isolation or replace a worker-process credential test.
"""
import os
from pathlib import Path


def _synthetic_dpapi_denial(process_handle: int) -> bool:
    import ctypes as c
    from ctypes import wintypes as w

    class Blob(c.Structure):
        _fields_ = [("size", w.DWORD), ("data", c.POINTER(c.c_ubyte))]

    crypt = c.WinDLL("crypt32", use_last_error=True)
    adv = c.WinDLL("advapi32", use_last_error=True)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    blob_ptr = c.POINTER(Blob)
    crypt.CryptProtectData.argtypes = [blob_ptr, w.LPCWSTR, blob_ptr, c.c_void_p, c.c_void_p, w.DWORD, blob_ptr]
    crypt.CryptProtectData.restype = w.BOOL
    crypt.CryptUnprotectData.argtypes = [blob_ptr, c.c_void_p, blob_ptr, c.c_void_p, c.c_void_p, w.DWORD, blob_ptr]
    crypt.CryptUnprotectData.restype = w.BOOL
    adv.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, c.POINTER(w.HANDLE)]
    adv.OpenProcessToken.restype = w.BOOL
    adv.DuplicateToken.argtypes = [w.HANDLE, c.c_int, c.POINTER(w.HANDLE)]
    adv.DuplicateToken.restype = w.BOOL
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
            # Microsoft requires process shutdown if reverting fails. This helper
            # runs only in the disposable hosted diagnostic process.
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


def check_actual_worker_credentials(bundle: Path) -> bool:
    """Hold each real worker on its private input pipe while checking its token."""
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_SURGICAL_DIAGNOSTIC") != "1"
            or os.environ.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC") != "1"):
        raise RuntimeError("hosted synthetic credential diagnostic required")
    import msvcrt
    from omnix.windows_lpac_worker import LpacWorker

    results = []
    for kind, argument in (("broker", "--provider-broker-worker"), ("guardian", "--guardian-secret-worker")):
        descriptors = []
        try:
            for _ in range(3):
                descriptors.extend(os.pipe())
            child_in, parent_in, parent_out, child_out, parent_err, child_err = descriptors
            children = (child_in, child_out, child_err)
            for fd in children:
                os.set_inheritable(fd, True)
            handles = tuple(msvcrt.get_osfhandle(fd) for fd in children)
            with LpacWorker(bundle / "omnix-isolated-worker.exe", (argument,), ipc_handles=handles,
                            stage_bundle=True, immutable_runtime=True, capture_token_boundaries=True) as worker:
                denied = _synthetic_dpapi_denial(worker._process.hProcess)
            results.append(denied)
            print(f"Hosted synthetic DPAPI worker-token check: kind={kind} "
                  f"result={'denied' if denied else 'access_observed'}; impersonation only")
        except (OSError, ValueError, RuntimeError):
            results.append(False)
            print(f"Hosted synthetic DPAPI worker-token check: kind={kind} result=unavailable")
        finally:
            for fd in descriptors:
                os.close(fd)
    return all(results)
