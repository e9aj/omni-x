"""Bounded PE import parsing for the hosted, read-only LPAC loader diagnostic."""

import struct

import pytest

from scripts.check_packaged_lpac_runtime_execute import classify_loader_context, direct_runtime_imports


def test_loader_context_redacts_and_preserves_inconclusive_controls():
    assert classify_loader_context("runtime-current-directory", 0, 71) == (
        "inherited current-directory reopen denied inside LPAC")
    assert classify_loader_context("runtime-known-dlls", 0, 73) == (
        "KnownDlls query/traverse denied inside LPAC")
    assert classify_loader_context("runtime-known-dlls", 74, 73) == (
        "runtime-known-dlls host positive control inconclusive")
    import pytest
    with pytest.raises(RuntimeError, match="unrecognised category"):
        classify_loader_context("runtime-known-dlls", 0, 99)
    with pytest.raises(ValueError, match="unknown loader-context"):
        classify_loader_context("custom-path", 0, 73)


def _synthetic_pe(import_name: bytes) -> bytes:
    data = bytearray(0x600)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 0x80)
    data[0x80:0x84] = b"PE\x00\x00"
    struct.pack_into("<H", data, 0x86, 1)       # one section
    struct.pack_into("<H", data, 0x94, 0xF0)    # PE32+ optional header size
    struct.pack_into("<H", data, 0x98, 0x20B)
    struct.pack_into("<I", data, 0x98 + 108, 16)
    struct.pack_into("<II", data, 0x98 + 120, 0x1000, 40)
    section = 0x98 + 0xF0
    struct.pack_into("<IIII", data, section + 8, 0x400, 0x1000, 0x400, 0x200)
    struct.pack_into("<I", data, 0x200 + 12, 0x1040)  # import name RVA
    data[0x240:0x240 + len(import_name)] = import_name
    data[0x240 + len(import_name)] = 0
    return bytes(data)


def test_direct_runtime_imports_reads_only_bounded_dll_names(tmp_path):
    image = tmp_path / "synthetic-python.dll"
    image.write_bytes(_synthetic_pe(b"VCRUNTIME140.dll"))
    assert direct_runtime_imports(image) == ("VCRUNTIME140.dll",)
    image.write_bytes(_synthetic_pe(b"..\\outside.dll"))
    with pytest.raises(RuntimeError, match="import name is invalid"):
        direct_runtime_imports(image)
