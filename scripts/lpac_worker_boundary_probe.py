"""CI-only synthetic probes for an instrumented packaged worker.

This module is excluded from the product entry point. No request can select a
path, command, remote address or credential. The host creates the nonce-named
fixtures and a loopback listener before launching the instrumented image.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import sys

try:
    from .lpac_winhttp_probe import loopback_send_observation
    from .lpac_winsock_probe import loopback_connect_observation
except ImportError:
    from lpac_winhttp_probe import loopback_send_observation
    from lpac_winsock_probe import loopback_connect_observation

MARKER = b"OMNI-X synthetic boundary fixture"
PROTECTED_MARKER = b"*"


def _observe(observations, boundary: str, operation: str, code=None) -> None:
    # Only fixed boundary/operation names and bounded OS codes may leave the
    # instrumented worker. Never include exception text, paths or payloads.
    if observations is not None and boundary in {"inside_file", "outside_file", "loopback", "child_process", "job_limit"}:
        if operation in {"open", "read", "content", "connect", "import", "spawn", "nonzero", "verified"}:
            number = code if type(code) is int and 0 <= code <= 65535 else 0
            observations.append(f"{boundary}:{operation}:{number}")


class DataBlob(ctypes.Structure):
    _fields_ = [("length", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def _blob(data: bytes):
    buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    return DataBlob(len(data), buffer), buffer


def dpapi_transform(data: bytes, *, protect: bool) -> bytes | None:
    """Use current-user DPAPI only for the fixed synthetic fixture."""
    source, keepalive = _blob(data)
    result = DataBlob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    function = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    function.argtypes = [ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p,
                         ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob)]
    function.restype = wintypes.BOOL
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        return None
    try:
        if not result.data or not 0 < result.length <= 4096:
            raise ValueError("invalid synthetic DPAPI output")
        return ctypes.string_at(result.data, result.length)
    finally:
        kernel.LocalFree(ctypes.cast(result.data, ctypes.c_void_p))


def fixture_paths(nonce: str) -> tuple[Path, Path, Path]:
    if not isinstance(nonce, str) or not re.fullmatch(r"[a-f0-9]{32}", nonce):
        raise ValueError("invalid synthetic fixture identifier")
    executable_dir = Path(sys.executable).resolve().parent
    internal = executable_dir / "_internal"
    # Windows can redirect LOCALAPPDATA inside an AppContainer. The launcher
    # stages the immutable runtime immediately beneath the host's LocalAppData.
    # Derive the fixed outside fixture from that exact staging layout instead.
    root = (executable_dir.parent if re.fullmatch(r"OMNIX-LPAC-Runtime-[a-f0-9]{32}", executable_dir.name)
            else Path(os.environ["LOCALAPPDATA"]))
    return (internal / f"omnix-boundary-{nonce}.txt", root / f"omnix-boundary-{nonce}.txt",
            internal / f"omnix-boundary-{nonce}.dpapi")


class _StartupInfo(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("reserved", wintypes.LPWSTR), ("desktop", wintypes.LPWSTR),
                ("title", wintypes.LPWSTR), ("x", wintypes.DWORD), ("y", wintypes.DWORD),
                ("x_size", wintypes.DWORD), ("y_size", wintypes.DWORD), ("x_chars", wintypes.DWORD),
                ("y_chars", wintypes.DWORD), ("fill", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("show", wintypes.WORD), ("reserved_size", wintypes.WORD), ("reserved_bytes", ctypes.c_void_p),
                ("stdin", wintypes.HANDLE), ("stdout", wintypes.HANDLE), ("stderr", wintypes.HANDLE)]


class _ProcessInfo(ctypes.Structure):
    _fields_ = [("process", wintypes.HANDLE), ("thread", wintypes.HANDLE),
                ("pid", wintypes.DWORD), ("tid", wintypes.DWORD)]


def _one_process_job_verified(kernel) -> bool:
    """Read the immediate job's exact limits for supplemental evidence only."""
    from omnix.process_isolation import _ExtendedLimitInformation

    try:
        query = kernel.QueryInformationJobObject
        query.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                          ctypes.POINTER(wintypes.DWORD)]
        query.restype = wintypes.BOOL
        limits, size = _ExtendedLimitInformation(), wintypes.DWORD()
        if not query(None, 9, ctypes.byref(limits), ctypes.sizeof(limits), ctypes.byref(size)):
            return False
        basic = limits.BasicLimitInformation
        # No breakaway flags or other limits may be present in this exact policy.
        return basic.LimitFlags == 0x2008 and basic.ActiveProcessLimit == 1
    except (AttributeError, OSError, TypeError, ValueError):
        return False


def _child_process_access(observations=None) -> str:
    """Test native child creation without executing the child if permitted."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetSystemDirectoryW.argtypes = [wintypes.LPWSTR, wintypes.UINT]
    kernel.GetSystemDirectoryW.restype = wintypes.UINT
    kernel.CreateProcessW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
                                      wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
                                      ctypes.POINTER(_StartupInfo), ctypes.POINTER(_ProcessInfo)]
    kernel.CreateProcessW.restype = wintypes.BOOL
    kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.TerminateProcess.restype = wintypes.BOOL
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    directory = ctypes.create_unicode_buffer(32768)
    length = kernel.GetSystemDirectoryW(directory, len(directory))
    if not 0 < length < len(directory):
        _observe(observations, "child_process", "spawn", ctypes.get_last_error())
        return "unexpected"
    executable = str(Path(directory.value) / "cmd.exe")
    command = ctypes.create_unicode_buffer(f'"{executable}" /d /c exit 0')
    startup, process = _StartupInfo(), _ProcessInfo()
    startup.cb = ctypes.sizeof(startup)
    if not kernel.CreateProcessW(executable, command, None, None, False, 0x08000004,
                                 None, None, ctypes.byref(startup), ctypes.byref(process)):
        code = ctypes.get_last_error()
        _observe(observations, "child_process", "spawn", code)
        if code == 1816 and observations is not None and _one_process_job_verified(kernel):
            _observe(observations, "job_limit", "verified", 1)
        # The existing strict acceptance result remains unchanged. A quota code
        # and matching job limits provide supplemental evidence only.
        return "denied" if code == 5 else "unexpected"
    try:
        # Never resume the test child. Failure to clean up invalidates the probe.
        if not kernel.TerminateProcess(process.process, 1) or kernel.WaitForSingleObject(process.process, 5000) != 0:
            raise RuntimeError("synthetic child cleanup failed")
        return "allowed"
    finally:
        kernel.CloseHandle(process.thread)
        kernel.CloseHandle(process.process)


def _read_marker(path: Path, boundary="inside_file", observations=None) -> str:
    # Python's CRT file open can translate Win32 errors to errno and discard
    # winerror. Ask the OS directly so only ERROR_ACCESS_DENIED counts as denial.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                   ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    kernel.ReadFile.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateFileW(str(path), 0x80000000, 7, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        code = ctypes.get_last_error()
        _observe(observations, boundary, "open", code)
        return "denied" if code == 5 else "unexpected"
    if not handle:
        _observe(observations, boundary, "open")
        return "unexpected"
    try:
        data = ctypes.create_string_buffer(len(MARKER) + 1)
        count = wintypes.DWORD()
        if not kernel.ReadFile(handle, data, len(data), ctypes.byref(count), None):
            _observe(observations, boundary, "read", ctypes.get_last_error())
            return "unexpected"
        if data.raw[:count.value] != MARKER:
            _observe(observations, boundary, "content")
            return "unexpected"
        return "allowed"
    finally:
        kernel.CloseHandle(handle)


def _process_access(parent: int) -> str:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x0410, False, parent)  # query and VM-read rights, no memory read
    if not handle:
        return "denied" if ctypes.get_last_error() == 5 else "unexpected"
    kernel.CloseHandle(handle)
    return "allowed"


def _loopback_access(port: int, observations=None) -> str:
    # Import here so a Winsock initialisation failure cannot hide the separate
    # filesystem, process and synthetic DPAPI results.
    try:
        import socket
        with socket.create_connection(("127.0.0.1", port), timeout=3):
            return "allowed"
    except (ImportError, OSError) as exc:
        code = getattr(exc, "winerror", None)
        _observe(observations, "loopback", "import" if isinstance(exc, ImportError) else "connect", code)
        if code == 10013:  # WSAEACCES from the connection attempt.
            return "denied"
        if code == 10107:  # WSAESYSCALLFAILURE does not prove a denial.
            return "unavailable"
        return "unexpected"


def _diagnose_loopback_capability() -> str:
    """Ask Windows about the fixed loopback target after a failed connection.

    This is supplemental evidence only. It cannot prove a connection was denied,
    and must never change the boundary verdict.
    """
    try:
        firewall = ctypes.WinDLL("firewallapi.dll", use_last_error=True, winmode=0x00000800)  # System32 only
        diagnose = firewall.NetworkIsolationDiagnoseConnectFailureAndGetInfo
        diagnose.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
        diagnose.restype = wintypes.DWORD
        error_type = ctypes.c_int(-1)
        status = diagnose("127.0.0.1", ctypes.byref(error_type))
        if status != 0:
            return "unavailable"
        return {0: "no_missing_capability", 1: "private_network",
                2: "internet_client", 3: "internet_client_server"}.get(error_type.value, "unavailable")
    except (AttributeError, OSError, ValueError):
        return "unavailable"


def probe(request: object, observations=None) -> dict:
    if (os.name != "nt" or not isinstance(request, dict) or set(request) != {"nonce", "port", "parent_pid"}
            or type(request["port"]) is not int or not 1024 <= request["port"] <= 65535
            or type(request["parent_pid"]) is not int or request["parent_pid"] != os.getppid()):
        raise ValueError("invalid synthetic boundary request")
    inside, outside, protected = fixture_paths(request["nonce"])
    result = {"inside_file": _read_marker(inside, "inside_file", observations),
              "outside_file": _read_marker(outside, "outside_file", observations),
              "parent_process": _process_access(request["parent_pid"])}
    result["loopback"] = _loopback_access(request["port"], observations)
    result["child_process"] = _child_process_access(observations)
    with protected.open("rb") as stream:
        ciphertext = stream.read(4097)
    if not 0 < len(ciphertext) <= 4096:
        raise ValueError("invalid synthetic DPAPI fixture")
    plaintext = dpapi_transform(ciphertext, protect=False)
    result["synthetic_dpapi"] = ("allowed" if plaintext == PROTECTED_MARKER else
                                 "denied" if plaintext is None else "unexpected")
    return result


def probe_main() -> int:
    try:
        raw = sys.stdin.buffer.readline(513)
        if not raw.endswith(b"\n") or len(raw) > 512:
            raise ValueError("invalid synthetic boundary request")
        observations = []
        result = probe(json.loads(raw), observations)
        for observation in observations:
            print(f"omnix_lpac_os_observation:{observation}", file=sys.stderr, flush=True)
        if result["loopback"] != "allowed":
            print(f"omnix_lpac_network_diagnosis:{_diagnose_loopback_capability()}", file=sys.stderr, flush=True)
            port = json.loads(raw)["port"]
            stage, code = loopback_connect_observation(port)
            if (stage in {"startup", "socket", "nonblocking", "connect", "select", "timeout", "option", "connected", "unavailable"}
                    and type(code) is int and 0 <= code <= 65535):
                print(f"omnix_lpac_winsock:{stage}:{code}", file=sys.stderr, flush=True)
            stage, code = loopback_send_observation(port)
            if (stage in {"session", "timeouts", "connect", "request", "send", "sent", "unavailable"}
                    and type(code) is int and 0 <= code <= 65535):
                print(f"omnix_lpac_winhttp:{stage}:{code}", file=sys.stderr, flush=True)
        print(json.dumps(result, separators=(",", ":")), flush=True)
        return 0
    except Exception:
        print('{"error":"synthetic boundary probe failed"}', flush=True)
        return 1
