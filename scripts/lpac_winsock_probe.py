"""Supplemental hosted LPAC probe for the owned numeric loopback listener.

No name resolution, proxy, external address or application data is used.
Results are diagnostic only and cannot change the isolation verdict.
"""
from __future__ import annotations

import ctypes
import os


def loopback_connect_observation(port: int) -> tuple[str, int]:
    """Observe native Winsock initialisation and a bounded loopback connect."""
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("invalid synthetic loopback port")
    if os.name != "nt":
        return "unavailable", 0

    class Address(ctypes.Structure):
        _fields_ = [("family", ctypes.c_ushort), ("port", ctypes.c_ushort),
                    ("address", ctypes.c_uint32), ("zero", ctypes.c_char * 8)]

    class SocketSet(ctypes.Structure):
        _fields_ = [("count", ctypes.c_uint), ("sockets", ctypes.c_size_t * 64)]

    class Timeout(ctypes.Structure):
        _fields_ = [("seconds", ctypes.c_long), ("microseconds", ctypes.c_long)]

    try:
        library = ctypes.WinDLL("ws2_32.dll", winmode=0x00000800)

        def bind(name, result, *arguments):
            function = getattr(library, name)
            function.argtypes = list(arguments)
            function.restype = result
            return function

        socket_type = ctypes.c_size_t
        startup = bind("WSAStartup", ctypes.c_int, ctypes.c_ushort, ctypes.c_void_p)
        cleanup = bind("WSACleanup", ctypes.c_int)
        error = bind("WSAGetLastError", ctypes.c_int)
        create = bind("socket", socket_type, ctypes.c_int, ctypes.c_int, ctypes.c_int)
        close = bind("closesocket", ctypes.c_int, socket_type)
        nonblocking = bind("ioctlsocket", ctypes.c_int, socket_type, ctypes.c_long, ctypes.POINTER(ctypes.c_ulong))
        connect = bind("connect", ctypes.c_int, socket_type, ctypes.POINTER(Address), ctypes.c_int)
        htons = bind("htons", ctypes.c_ushort, ctypes.c_ushort)
        select = bind("select", ctypes.c_int, ctypes.c_int, ctypes.c_void_p,
                      ctypes.POINTER(SocketSet), ctypes.POINTER(SocketSet), ctypes.POINTER(Timeout))
        option = bind("getsockopt", ctypes.c_int, socket_type, ctypes.c_int, ctypes.c_int,
                      ctypes.c_void_p, ctypes.POINTER(ctypes.c_int))

        # Aligned storage exceeds WSADATA on both Windows architectures.
        data = (ctypes.c_uint64 * 64)()
        result = startup(0x0202, ctypes.byref(data))
        if result:
            return "startup", result
        handle = None
        try:
            handle = create(2, 1, 6)  # AF_INET, SOCK_STREAM, IPPROTO_TCP
            if handle == ctypes.c_size_t(-1).value:
                handle = None
                return "socket", error()
            enabled = ctypes.c_ulong(1)
            if nonblocking(handle, ctypes.c_long(0x8004667e), ctypes.byref(enabled)):
                return "nonblocking", error()
            # The address bytes are fixed to 127.0.0.1 in network order.
            address = Address(2, htons(port), int.from_bytes(b"\x7f\x00\x00\x01", "little"))
            if connect(handle, ctypes.byref(address), ctypes.sizeof(address)) == 0:
                return "connected", 0
            code = error()
            if code != 10035:  # WSAEWOULDBLOCK
                return "connect", code
            writable, failed = SocketSet(), SocketSet()
            writable.count = failed.count = 1
            writable.sockets[0] = failed.sockets[0] = handle
            timeout = Timeout(2, 0)
            ready = select(0, None, ctypes.byref(writable), ctypes.byref(failed), ctypes.byref(timeout))
            if ready < 0:
                return "select", error()
            if ready == 0:
                return "timeout", 0
            value, size = ctypes.c_int(), ctypes.c_int(ctypes.sizeof(ctypes.c_int))
            if option(handle, 0xffff, 0x1007, ctypes.byref(value), ctypes.byref(size)):
                return "option", error()
            return ("connect", value.value) if value.value else ("connected", 0)
        finally:
            if handle is not None:
                close(handle)
            cleanup()
    except (AttributeError, OSError):
        return "unavailable", 0
