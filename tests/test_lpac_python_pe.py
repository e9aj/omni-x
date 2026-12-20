"""Static PE metadata checks use synthetic images; they never launch a worker."""
from __future__ import annotations

from pathlib import Path
import hashlib
import struct

import pytest

from scripts.check_lpac_python_pe import inspect_packaged_runtime, inspect_python_pe


def synthetic_pe(*, delay_name: bytes = b"private-runtime.dll", manifest: bool = True,
                 tls_callback: bool = False) -> bytearray:
    data = bytearray(0x800)

    def u16(offset: int, value: int) -> None:
        struct.pack_into("<H", data, offset, value)

    def u32(offset: int, value: int) -> None:
        struct.pack_into("<I", data, offset, value)

    def u64(offset: int, value: int) -> None:
        struct.pack_into("<Q", data, offset, value)

    data[:2] = b"MZ"
    u32(0x3C, 0x80)
    data[0x80:0x84] = b"PE\0\0"
    u16(0x86, 1)
    u16(0x94, 0xF0)
    optional = 0x98
    u16(optional, 0x20B)
    u32(optional + 16, 0x1100)
    u64(optional + 24, 0x180000000)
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
    if tls_callback:
        u32(optional + 112 + 9 * 8, 0x1300)
        u32(optional + 112 + 9 * 8 + 4, 40)
        u64(0x500 + 24, 0x180001500)
        u64(0x700, 0x180001100)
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
                      "entry_point_present": True, "tls_callback_count": 0,
                      "embedded_manifest_present": True, "external_manifest_present": False,
                      "manifest_category": "embedded"}
    (tmp_path / "python313.dll.manifest").write_text("private fixture content", encoding="utf-8")
    both = inspect_python_pe(runtime)
    assert both["manifest_category"] == "both"
    assert "private fixture content" not in str(both)
    runtime.write_bytes(synthetic_pe(manifest=False))
    assert inspect_python_pe(runtime)["manifest_category"] == "external"


def test_manifest_resource_details_are_opt_in_and_hash_exact_bytes(tmp_path):
    runtime = tmp_path / "synthetic.dll"
    image = synthetic_pe()
    struct.pack_into("<I", image, 0x430, 3)
    runtime.write_bytes(image)
    assert "manifest_resources" not in inspect_python_pe(runtime)
    details = inspect_python_pe(runtime, include_manifest_details=True)["manifest_resources"]
    assert details == [(3, hashlib.sha256(b"SYNTHETC").hexdigest())]
    assert "SYNTHETC" not in str(details)


def test_pe_metadata_bounds_tls_callbacks_without_exposing_addresses(tmp_path: Path):
    runtime = tmp_path / "python313.dll"
    runtime.write_bytes(synthetic_pe(tls_callback=True))
    result = inspect_python_pe(runtime)
    assert result["entry_point_present"] is True and result["tls_callback_count"] == 1
    assert "180001100" not in str(result) and "180001500" not in str(result)
    malformed = synthetic_pe(tls_callback=True)
    struct.pack_into("<Q", malformed, 0x500 + 24, 0x17fffffff)
    runtime.write_bytes(malformed)
    with pytest.raises(ValueError, match="TLS callback table"):
        inspect_python_pe(runtime)

    malformed = synthetic_pe(tls_callback=True)
    struct.pack_into("<I", malformed, 0x98 + 112 + 9 * 8 + 4, 8)
    runtime.write_bytes(malformed)
    with pytest.raises(ValueError, match="TLS directory"):
        inspect_python_pe(runtime)
    malformed = synthetic_pe()
    struct.pack_into("<H", malformed, 0x94, 104)
    runtime.write_bytes(malformed)
    with pytest.raises(ValueError, match="optional header"):
        inspect_python_pe(runtime)

def test_normal_import_metadata_is_opt_in_and_strict(tmp_path):
    image = synthetic_pe()
    optional = 0x98
    struct.pack_into("<II", image, optional + 112 + 8, 0x1400, 40)
    struct.pack_into("<I", image, 0x600 + 12, 0x1480)
    image[0x680:0x68e] = b"PYTHON313.dll\0"
    runtime = tmp_path / "synthetic.dll"
    runtime.write_bytes(image)
    assert "imports" not in inspect_python_pe(runtime)
    assert inspect_python_pe(runtime, include_imports=True)["imports"] == ["python313.dll"]
    image[0x680:0x68e] = b"..\\private.dll\0"
    runtime.write_bytes(image)
    with pytest.raises(ValueError, match="import name"):
        inspect_python_pe(runtime, include_imports=True)


def test_export_metadata_requires_valid_bounded_names_and_ordinals(tmp_path):
    image = synthetic_pe(manifest=False)
    struct.pack_into("<H", image, 0x84, 0x8664)
    struct.pack_into("<H", image, 0x96, 0x2000)
    struct.pack_into("<II", image, 0x98 + 112, 0x1400, 0x180)
    # Export directory, function RVA, name RVA and ordinal.
    struct.pack_into("<IIIII", image, 0x600 + 20, 1, 1, 0x1440, 0x1448, 0x1450)
    struct.pack_into("<I", image, 0x640, 0x1100)
    struct.pack_into("<I", image, 0x648, 0x1460)
    struct.pack_into("<H", image, 0x650, 0)
    image[0x660:0x66e] = b"Py_Initialize\0"
    runtime = tmp_path / "python313.dll"
    runtime.write_bytes(image)
    result = inspect_python_pe(runtime, include_exports=True)
    assert result["machine"] == 0x8664 and result["pe32_plus"] and result["dll"]
    assert result["exports"] == ["Py_Initialize"] and result["export_function_count"] == 1
    assert result["certificate_table_present"] is False
    struct.pack_into("<H", image, 0x650, 1)
    runtime.write_bytes(image)
    with pytest.raises(ValueError, match="ordinal"):
        inspect_python_pe(runtime, include_exports=True)
    struct.pack_into("<H", image, 0x650, 0)
    image[0x660:0x66e] = b"bad-name!\0"
    runtime.write_bytes(image)
    with pytest.raises(ValueError, match="export name"):
        inspect_python_pe(runtime, include_exports=True)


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
