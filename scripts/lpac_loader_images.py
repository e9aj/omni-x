"""Create a diagnostic-only PE copy with its entry point disabled.

The output is never used for product execution or distributed. Comparing it
with a byte-identical renamed control isolates entry-point initialisation.
"""
import struct


def without_entry_point(data: bytes) -> bytes:
    if not 0x100 <= len(data) <= 64 * 1024 * 1024 or data[:2] != b"MZ":
        raise ValueError("invalid bounded PE image")
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    optional = pe + 24
    if (pe < 0x40 or optional + 20 > len(data) or data[pe:pe + 4] != b"PE\0\0"
            or struct.unpack_from("<H", data, pe + 20)[0] < 20
            or struct.unpack_from("<H", data, optional)[0] not in (0x10B, 0x20B)):
        raise ValueError("invalid PE optional header")
    entry = optional + 16
    if not struct.unpack_from("<I", data, entry)[0]:
        raise ValueError("PE image has no entry point")
    result = bytearray(data)
    struct.pack_into("<I", result, entry, 0)
    return bytes(result)
