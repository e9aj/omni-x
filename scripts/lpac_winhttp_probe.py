"""Supplemental hosted-only WinHTTP control for the fixed LPAC loopback fixture.

This probe never resolves a hostname, uses a proxy or receives a response.
Its result is diagnostic evidence and cannot authorise worker execution.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes


def loopback_send_observation(port: int) -> tuple[str, int]:
    """Attempt one bounded HTTP send to the host's synthetic listener."""
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("invalid synthetic loopback port")
    handles = []
    try:
        library = ctypes.WinDLL("winhttp.dll", use_last_error=True, winmode=0x00000800)

        def bind(name, result, *arguments):
            function = getattr(library, name)
            function.argtypes = list(arguments)
            function.restype = result
            return function

        handle = ctypes.c_void_p
        close = bind("WinHttpCloseHandle", wintypes.BOOL, handle)
        open_session = bind("WinHttpOpen", handle, wintypes.LPCWSTR, wintypes.DWORD,
                            wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD)
        timeouts = bind("WinHttpSetTimeouts", wintypes.BOOL, handle, *([ctypes.c_int] * 4))
        connect = bind("WinHttpConnect", handle, handle, wintypes.LPCWSTR, wintypes.WORD, wintypes.DWORD)
        request = bind("WinHttpOpenRequest", handle, handle, wintypes.LPCWSTR, wintypes.LPCWSTR,
                       wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD)
        send = bind("WinHttpSendRequest", wintypes.BOOL, handle, wintypes.LPCWSTR, wintypes.DWORD,
                    ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t)

        def owned(value, stage):
            if not value:
                return None, (stage, ctypes.get_last_error())
            handles.append(value)
            return value, None

        session, failure = owned(open_session("OMNI-X synthetic fixture", 1, None, None, 0), "session")
        if failure:
            return failure
        try:
            if not timeouts(session, 3000, 3000, 3000, 3000):
                return "timeouts", ctypes.get_last_error()
            connection, failure = owned(connect(session, "127.0.0.1", port, 0), "connect")
            if failure:
                return failure
            message, failure = owned(request(connection, "GET", "/omnix-lpac-boundary", None, None, None, 0), "request")
            if failure:
                return failure
            if not send(message, None, 0, None, 0, 0, 0):
                return "send", ctypes.get_last_error()
            return "sent", 0
        finally:
            for item in reversed(handles):
                close(item)
    except (AttributeError, OSError):
        return "unavailable", 0
