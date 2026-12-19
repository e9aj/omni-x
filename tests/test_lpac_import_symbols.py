import struct

import pytest

from scripts.lpac_import_symbols import import_symbols


def image():
    data = bytearray(0x800)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 0x80)
    data[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", data, 0x86, 1)
    struct.pack_into("<H", data, 0x94, 0xF0)
    struct.pack_into("<H", data, 0x98, 0x20B)
    struct.pack_into("<I", data, 0x98 + 108, 16)
    struct.pack_into("<I", data, 0x98 + 120, 0x1000)
    struct.pack_into("<IIII", data, 0x98 + 0xF0 + 8, 0x600, 0x1000, 0x600, 0x200)
    struct.pack_into("<I", data, 0x200, 0x1080)
    struct.pack_into("<I", data, 0x20C, 0x1040)
    data[0x240:0x24D] = b"kernel32.dll\0"
    struct.pack_into("<QQQ", data, 0x280, 0x10C0, (1 << 63) | 42, 0)
    data[0x2C2:0x2CB] = b"TestFunc\0"
    return data


def test_exact_names_and_ordinals_are_bounded(tmp_path):
    path = tmp_path / "fixture.dll"
    path.write_bytes(image())
    assert import_symbols(path) == (("kernel32.dll", "TestFunc"), ("kernel32.dll", "#42"))


def test_invalid_names_and_truncated_thunks_fail_closed(tmp_path):
    path = tmp_path / "fixture.dll"
    data = image()
    data[0x2C2:0x2C5] = b"../"
    path.write_bytes(data)
    with pytest.raises(ValueError, match="symbol"):
        import_symbols(path)
    data = image()
    struct.pack_into("<I", data, 0x200, 0x15FF)
    path.write_bytes(data)
    with pytest.raises(ValueError, match="outside"):
        import_symbols(path)
