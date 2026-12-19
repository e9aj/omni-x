"""Bounded, read-only PE import symbol extraction for hosted LPAC diagnostics."""
from __future__ import annotations

from pathlib import Path
import re
import struct

MAX_SYMBOLS = 16_384


def import_symbols(path: Path) -> tuple[tuple[str, str], ...]:
    if path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("PE image exceeds diagnostic limit")
    data = path.read_bytes()

    def read(fmt: str, offset: int) -> int:
        if offset < 0 or offset + struct.calcsize(fmt) > len(data):
            raise ValueError("truncated PE image")
        return struct.unpack_from(fmt, data, offset)[0]

    if data[:2] != b"MZ":
        raise ValueError("invalid PE image")
    pe = read("<I", 0x3C)
    if data[pe:pe + 4] != b"PE\0\0":
        raise ValueError("invalid PE signature")
    sections, optional_size = read("<H", pe + 6), read("<H", pe + 20)
    optional = pe + 24
    magic = read("<H", optional)
    if not 1 <= sections <= 96 or magic not in (0x10B, 0x20B):
        raise ValueError("unsupported PE image")
    width, directory = (8, 112) if magic == 0x20B else (4, 96)
    if optional_size < directory + 16 or read("<I", optional + directory - 4) < 2:
        raise ValueError("missing PE import directory")
    table = optional + optional_size
    ranges = []
    for index in range(sections):
        section = table + index * 40
        size, rva, raw_size, raw = (read("<I", section + n) for n in (8, 12, 16, 20))
        ranges.append((rva, min(max(size, raw_size), raw_size), raw))

    def offset(rva: int, length: int = 1) -> int:
        for start, size, raw in ranges:
            if start <= rva and rva - start + length <= size and raw + rva - start + length <= len(data):
                return raw + rva - start
        raise ValueError("PE import outside file sections")

    def string(rva: int, limit: int) -> str:
        start = offset(rva)
        end = data.find(b"\0", start, min(len(data), start + limit + 1))
        if end < 0 or offset(rva, end - start + 1) != start:
            raise ValueError("invalid PE import string")
        try:
            return data[start:end].decode("ascii")
        except UnicodeDecodeError as exc:
            raise ValueError("invalid PE import string") from exc

    imports = read("<I", optional + directory + 8)
    if not imports:
        raise ValueError("missing PE imports")
    result: list[tuple[str, str]] = []
    for index in range(32):
        descriptor = offset(imports + index * 20, 20)
        if data[descriptor:descriptor + 20] == bytes(20):
            return tuple(result)
        thunk = read("<I", descriptor) or read("<I", descriptor + 16)
        module = string(read("<I", descriptor + 12), 80)
        if not thunk or not re.fullmatch(r"[A-Za-z0-9_.-]{1,76}\.dll", module, re.I):
            raise ValueError("invalid PE import descriptor")
        for entry in range(4096):
            location = offset(thunk + entry * width, width)
            value = read("<Q" if width == 8 else "<I", location)
            if not value:
                break
            if value & (1 << (width * 8 - 1)):
                if value & ~((1 << (width * 8 - 1)) | 0xFFFF):
                    raise ValueError("invalid PE import ordinal")
                symbol = f"#{value & 0xFFFF}"
            else:
                symbol = string(value + 2, 512)
                if not re.fullmatch(r"[A-Za-z0-9_?@$.-]{1,512}", symbol):
                    raise ValueError("invalid PE import symbol")
            result.append((module, symbol))
            if len(result) > MAX_SYMBOLS:
                raise ValueError("PE import symbol limit exceeded")
        else:
            raise ValueError("unterminated PE import thunk")
    raise ValueError("PE import descriptor limit exceeded")
