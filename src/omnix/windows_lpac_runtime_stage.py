"""Private, read/execute-only runtime staging for an opt-in Windows LPAC experiment.

The host owns a new directory. Its package SID can read and execute inherited
contents, while the host user and SYSTEM can maintain them. The existing
AppContainer profile remains the worker's separate writable scratch area.
"""
from __future__ import annotations

import ctypes
from ctypes import POINTER, Structure, byref, c_void_p, create_string_buffer, sizeof, wintypes
from pathlib import Path
import re
import uuid


class _SecurityAttributes(Structure):
    _fields_ = [("length", wintypes.DWORD), ("descriptor", c_void_p), ("inherit", wintypes.BOOL)]


def runtime_dacl(user_sid: str, package_sid: str) -> str:
    """Build a protected DACL containing only the host, SYSTEM and this package."""
    if (not re.fullmatch(r"S-1-5-\d+(?:-\d+)+", user_sid) or
            not re.fullmatch(r"S-1-15-2-\d+(?:-\d+)+", package_sid)):
        raise ValueError("invalid runtime staging identity")
    # OWNER RIGHTS removes the owner's implicit WRITE_DAC. The host user
    # retains full control through its explicit ACE. The package gets RX.
    return (f"D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{user_sid})"
            f"(A;OICI;RC;;;OW)(A;OICI;0x1200a9;;;{package_sid})")


def _bind(dll, name, result, *arguments):
    method = getattr(dll, name)
    method.restype = result
    method.argtypes = list(arguments)
    return method


def _host_user_sid(kernel, advapi) -> str:
    process = _bind(kernel, "GetCurrentProcess", c_void_p)()
    token, text = c_void_p(), c_void_p()
    if not advapi.OpenProcessToken(process, 0x0008, byref(token)):
        raise OSError("runtime staging host token unavailable")
    try:
        size = wintypes.DWORD()
        advapi.GetTokenInformation(token, 1, None, 0, byref(size))  # TokenUser
        if not sizeof(c_void_p) <= size.value <= 65536:
            raise OSError("runtime staging host identity unavailable")
        data = create_string_buffer(size.value)
        if not advapi.GetTokenInformation(token, 1, data, len(data), byref(size)):
            raise OSError("runtime staging host identity unavailable")
        sid = c_void_p.from_buffer(data).value
        if not sid or not advapi.ConvertSidToStringSidW(sid, byref(text)):
            raise OSError("runtime staging host identity unavailable")
        return ctypes.wstring_at(text)
    finally:
        if text:
            kernel.LocalFree(text)
        kernel.CloseHandle(token)


def create_runtime_directory(base: Path, kernel, advapi, package_sid) -> Path:
    """Create a fresh protected directory without modifying any existing ACL."""
    if not base.is_absolute() or base.resolve(strict=True) != base or not base.is_dir():
        raise ValueError("runtime staging base is not an exact local directory")
    drive_type = _bind(kernel, "GetDriveTypeW", wintypes.UINT, wintypes.LPCWSTR)(base.anchor)
    if drive_type != 3:  # DRIVE_FIXED; never stage on a remote or removable volume.
        raise ValueError("runtime staging requires a fixed local volume")
    package_text = c_void_p()
    descriptor = c_void_p()
    if not advapi.ConvertSidToStringSidW(package_sid, byref(package_text)):
        raise OSError("runtime staging package identity unavailable")
    try:
        dacl = runtime_dacl(_host_user_sid(kernel, advapi), ctypes.wstring_at(package_text))
        if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(dacl, 1, byref(descriptor), None):
            raise OSError("runtime staging security descriptor unavailable")
        try:
            create = _bind(kernel, "CreateDirectoryW", wintypes.BOOL, wintypes.LPCWSTR, POINTER(_SecurityAttributes))
            attrs = _SecurityAttributes(sizeof(_SecurityAttributes), descriptor, False)
            root = base / ("OMNIX-LPAC-Runtime-" + uuid.uuid4().hex)
            if not create(str(root), byref(attrs)):
                raise OSError("protected runtime directory could not be created")
            return root
        finally:
            kernel.LocalFree(descriptor)
    finally:
        kernel.LocalFree(package_text)


def immutable_access_valid(granted: int, *, require_read_execute: bool) -> bool:
    # FILE_WRITE_DATA/APPEND_DATA/WRITE_EA/DELETE_CHILD/WRITE_ATTRIBUTES,
    # DELETE, WRITE_DAC and WRITE_OWNER. READ_DATA and EXECUTE are required
    # on staged objects. A parent check only requires absence of these rights.
    forbidden = 0x0002 | 0x0004 | 0x0010 | 0x0040 | 0x0100 | 0x10000 | 0x40000 | 0x80000
    required = 0x0001 | 0x0020
    return not (granted & forbidden) and (not require_read_execute or granted & required == required)


def verify_runtime_access(process, paths: list[Path], parent: Path, kernel, advapi, mapping_type) -> None:
    """Check the actual suspended worker token against every staged DACL."""
    get_security = _bind(advapi, "GetNamedSecurityInfoW", wintypes.DWORD, wintypes.LPWSTR,
                         wintypes.DWORD, wintypes.DWORD, c_void_p, c_void_p, c_void_p, c_void_p,
                         POINTER(c_void_p))
    token, duplicate = c_void_p(), c_void_p()
    if not advapi.OpenProcessToken(process, 0x0008 | 0x0002, byref(token)):
        raise OSError("runtime worker token unavailable")
    try:
        if not advapi.DuplicateToken(token, 2, byref(duplicate)):
            raise OSError("runtime worker token could not be checked")
        # An ancestor's DELETE_CHILD could allow replacement of a protected
        # directory even when the directory itself denies DELETE.
        for path, required in [*((path, False) for path in (parent, *parent.parents)),
                               *((path, True) for path in paths)]:
            descriptor = c_void_p()
            # SE_FILE_OBJECT, OWNER | GROUP | DACL_SECURITY_INFORMATION.
            if get_security(str(path), 1, 7, None, None, None, None, byref(descriptor)) != 0:
                raise OSError("runtime file security could not be read")
            try:
                mapping = mapping_type(0x120089, 0x120116, 0x1200a0, 0x1f01ff)
                privileges = create_string_buffer(1024)
                size, granted, access = wintypes.DWORD(len(privileges)), wintypes.DWORD(), wintypes.BOOL()
                if not advapi.AccessCheck(descriptor, duplicate, 0x02000000, byref(mapping), privileges,
                                          byref(size), byref(granted), byref(access)):
                    raise OSError("runtime file access could not be checked")
                if (required and not access.value) or not immutable_access_valid(granted.value, require_read_execute=required):
                    raise PermissionError("runtime file access exceeds the required isolation policy")
            finally:
                kernel.LocalFree(descriptor)
    finally:
        if duplicate:
            kernel.CloseHandle(duplicate)
        kernel.CloseHandle(token)
