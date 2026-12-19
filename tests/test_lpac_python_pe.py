"""Static PE metadata checks use synthetic images; they never launch a worker."""
from __future__ import annotations

from pathlib import Path
import struct

import pytest

from scripts.check_lpac_python_pe import inspect_packaged_runtime, inspect_python_pe


def synthetic_pe(*, delay_name: bytes = b"private-runtime.dll", manifest: bool = True) -> bytearray:
    data = bytearray(0x800)

    def u16(offset: int, value: int) -> None:
        struct.pack_into("<H", data, offset, value)

    def u32(offset: int, value: int) -> None:
        struct.pack_into("<I", data, offset, value)

    data[:2] = b"MZ"
    u32(0x3C, 0x80)
    data[0x80:0x84] = b"PE\0\0"
    u16(0x86, 1)
    u16(0x94, 0xF0)
    optional = 0x98
    u16(optional, 0x20B)
    u32(optional + 108, 16)
    u32(optional + 112 + 13 * 8, 0x1100)
    u32(optional + 112 + 13 * 8 + 4, 64)
    u32(optional + 112 + 2 * 8, 0x1200)
    u32(optional + 112 + 2 * 8 + 4, 0xC0)
    section = optional + 0xF0
    u32(section + 8, 0x600)
    u32(section + 12, 0x1000)
    u32(section + 16, 0x600)
    u32(section + 20, 0x200)
    u32(0x300, 1)
    u32(0x304, 0x1180)
    data[0x380:0x380 + len(delay_name) + 1] = delay_name + b"\0"
    if manifest:
        # Resource type RT_MANIFEST -> name -> language -> bounded data entry.
        u16(0x400 + 14, 1)
        u32(0x410, 24)
        u32(0x414, 0x80000020)
        u16(0x420 + 14, 1)
        u32(0x430, 1)
        u32(0x434, 0x80000040)
        u16(0x440 + 14, 1)
        u32(0x450, 1033)
        u32(0x454, 0x60)
        u32(0x460, 0x1280)
        u32(0x464, 8)
        data[0x480:0x488] = b"SYNTHETC"
    return data


def test_pe_metadata_reports_only_validated_names_and_manifest_category(tmp_path: Path):
    runtime = tmp_path / "python313.dll"
    runtime.write_bytes(synthetic_pe())
    result = inspect_python_pe(runtime)
    assert result == {"delay_import_count": 1, "delay_imports": ["private-runtime.dll"],
                      "embedded_manifest_present": True, "external_manifest_present": False,
                      "manifest_category": "embedded"}
    (tmp_path / "python313.dll.manifest").write_text("private fixture content", encoding="utf-8")
    both = inspect_python_pe(runtime)
    assert both["manifest_category"] == "both"
    assert "private fixture content" not in str(both)
    runtime.write_bytes(synthetic_pe(manifest=False))
    assert inspect_python_pe(runtime)["manifest_category"] == "external"


def test_pe_metadata_rejects_unsafe_names_malformed_tables_and_redirects(tmp_path: Path):
    runtime = tmp_path / "python313.dll"
    runtime.write_bytes(synthetic_pe(delay_name=b"..\\private.dll"))
    with pytest.raises(ValueError, match="delay-import name"):
        inspect_python_pe(runtime)
    invalid = synthetic_pe()
    struct.pack_into("<I", invalid, 0x300, 0)  # unsupported VA-based delay descriptor
    runtime.write_bytes(invalid)
    with pytest.raises(ValueError, match="attributes"):
        inspect_python_pe(runtime)
    invalid = synthetic_pe()
    struct.pack_into("<I", invalid, 0x320, 1)
    struct.pack_into("<I", invalid, 0x324, 0x1180)  # two valid descriptors, no terminator
    runtime.write_bytes(invalid)
    with pytest.raises(ValueError, match="unterminated"):
        inspect_python_pe(runtime)
    runtime.write_bytes(synthetic_pe())
    with pytest.raises(ValueError, match="size limit"):
        inspect_python_pe(runtime, max_bytes=100)
    target = tmp_path / "target.dll"
    target.write_bytes(synthetic_pe())
    runtime.unlink()
    try:
        runtime.symlink_to(target)
    except (OSError, NotImplementedError):
        return  # Windows developer-mode symlink privilege may be unavailable.
    with pytest.raises(ValueError, match="unavailable"):
        inspect_python_pe(runtime)


def test_packaged_wrapper_requires_exact_onedir_entry(tmp_path: Path):
    bundle = tmp_path / "bundle"
    internal = bundle / "_internal"
    internal.mkdir(parents=True)
    (internal / "python313.dll").write_bytes(synthetic_pe())
    with pytest.raises(ValueError, match="onedir backend"):
        inspect_packaged_runtime(bundle)
    (bundle / "omnix-backend.exe").write_bytes(b"synthetic entry")
    result = inspect_packaged_runtime(bundle)
    assert result["delay_imports"] == ["private-runtime.dll"]
    assert str(bundle) not in str(result)
