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


def without_manifest_resource(data: bytes) -> bytes:
    """Remove only RT_MANIFEST from a disposable PE resource index.

    Resource payloads, executable code, imports and the original file remain
    untouched. This diagnostic copy must never be distributed or executed as
    a product runtime.
    """
    if not 0x100 <= len(data) <= 64 * 1024 * 1024 or data[:2] != b"MZ":
        raise ValueError("invalid bounded PE image")

    def read(fmt: str, offset: int) -> int:
        if offset < 0 or offset + struct.calcsize(fmt) > len(data):
            raise ValueError("invalid PE resource structure")
        return struct.unpack_from(fmt, data, offset)[0]

    pe = read("<I", 0x3C)
    if pe < 0x40 or data[pe:pe + 4] != b"PE\0\0":
        raise ValueError("invalid PE signature")
    count, optional_size = read("<H", pe + 6), read("<H", pe + 20)
    optional = pe + 24
    magic = read("<H", optional)
    directory = 112 if magic == 0x20B else 96 if magic == 0x10B else 0
    if not directory or not 1 <= count <= 96 or optional_size < directory + 24:
        raise ValueError("invalid PE optional header")
    if read("<I", optional + directory - 4) < 3:
        raise ValueError("missing PE resource directory")
    rva, size = read("<I", optional + directory + 16), read("<I", optional + directory + 20)
    if not rva or not 24 <= size <= 1024 * 1024:
        raise ValueError("invalid PE resource directory")
    root = None
    for index in range(count):
        section = optional + optional_size + index * 40
        start, raw_size, raw = read("<I", section + 12), read("<I", section + 16), read("<I", section + 20)
        relative = rva - start
        if 0 <= relative and relative + size <= raw_size and raw + relative + size <= len(data):
            root = raw + relative
            break
    if root is None:
        raise ValueError("PE resources outside file sections")
    named, ids = read("<H", root + 12), read("<H", root + 14)
    total = named + ids
    if not 1 <= total <= 128 or 16 + total * 8 > size:
        raise ValueError("invalid PE resource index")
    matches = [i for i in range(named, total) if read("<I", root + 16 + 8 * i) == 24]
    if len(matches) != 1:
        raise ValueError("expected exactly one manifest resource type")
    entry = root + 16 + 8 * matches[0]
    end = root + 16 + 8 * total
    result = bytearray(data)
    result[entry:end - 8] = data[entry + 8:end]
    result[end - 8:end] = bytes(8)
    struct.pack_into("<H", result, root + 14, ids - 1)
    return bytes(result)
