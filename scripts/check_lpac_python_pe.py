"""Bounded, read-only PE metadata check for the packaged LPAC Python runtime.

Only validated DLL basenames and fixed manifest-presence categories are emitted.
This cannot establish that any dependency loads or that product isolation works.
"""
from __future__ import annotations

import json
import hashlib
import os
from pathlib import Path
import re
import stat
import struct


MAX_PE_BYTES = 64 * 1024 * 1024
_DLL_NAME = re.compile(r"[A-Za-z0-9_+.-]{1,76}\.dll", re.IGNORECASE)


def inspect_python_pe(runtime: Path, *, max_bytes: int = MAX_PE_BYTES,
                      include_imports: bool = False, include_exports: bool = False,
                      include_manifest_details: bool = False) -> dict[str, object]:
    """Inspect PE directories without loading an image or exposing resource data."""
    if not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or not 1 <= max_bytes <= MAX_PE_BYTES:
        raise ValueError("PE metadata limit is invalid")
    info = runtime.lstat()
    if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode) or not 1 <= info.st_size <= max_bytes:
        raise ValueError("packaged Python PE is unavailable or exceeds its size limit")
    with runtime.open("rb") as image:
        data = image.read(max_bytes + 1)
    if len(data) != info.st_size or len(data) < 0x40 or data[:2] != b"MZ":
        raise ValueError("packaged Python PE header is invalid")

    def u16(offset: int) -> int:
        if offset < 0 or offset + 2 > len(data):
            raise ValueError("packaged Python PE structure is truncated")
        return struct.unpack_from("<H", data, offset)[0]

    def u32(offset: int) -> int:
        if offset < 0 or offset + 4 > len(data):
            raise ValueError("packaged Python PE structure is truncated")
        return struct.unpack_from("<I", data, offset)[0]

    def u64(offset: int) -> int:
        if offset < 0 or offset + 8 > len(data):
            raise ValueError("packaged Python PE structure is truncated")
        return struct.unpack_from("<Q", data, offset)[0]

    pe = u32(0x3C)
    if pe + 24 > len(data) or data[pe:pe + 4] != b"PE\0\0":
        raise ValueError("packaged Python PE signature is invalid")
    sections_count, optional_size = u16(pe + 6), u16(pe + 20)
    optional = pe + 24
    if not 1 <= sections_count <= 96 or optional_size < 96 or optional + optional_size > len(data):
        raise ValueError("packaged Python PE headers are invalid")
    magic = u16(optional)
    if magic == 0x20B:
        if optional_size < 112:
            raise ValueError("packaged Python PE optional header is truncated")
        directory_count, directory_start = u32(optional + 108), optional + 112
        image_base, pointer_size, tls_size, callback_field = u64(optional + 24), 8, 40, 24
    elif magic == 0x10B:
        if optional_size < 96:
            raise ValueError("packaged Python PE optional header is truncated")
        directory_count, directory_start = u32(optional + 92), optional + 96
        image_base, pointer_size, tls_size, callback_field = u32(optional + 28), 4, 24, 12
    else:
        raise ValueError("packaged Python PE format is unsupported")
    if directory_count > 32 or directory_start > optional + optional_size or directory_start + min(directory_count, 16) * 8 > optional + optional_size:
        raise ValueError("packaged Python PE directory table is invalid")
    section_table = optional + optional_size
    if section_table + sections_count * 40 > len(data):
        raise ValueError("packaged Python PE section table is invalid")

    def offset_for(rva: int, length: int) -> int:
        if rva <= 0 or length <= 0:
            raise ValueError("packaged Python PE RVA is invalid")
        for index in range(sections_count):
            section = section_table + index * 40
            virtual_size, virtual_address = u32(section + 8), u32(section + 12)
            raw_size, raw_start = u32(section + 16), u32(section + 20)
            relative = rva - virtual_address
            if 0 <= relative < max(virtual_size, raw_size):
                if relative + length <= raw_size and raw_start + relative + length <= len(data):
                    return raw_start + relative
                break
        raise ValueError("packaged Python PE RVA is outside its file sections")

    def directory(index: int) -> tuple[int, int]:
        if directory_count <= index:
            return 0, 0
        start = directory_start + index * 8
        if start + 8 > optional + optional_size:
            raise ValueError("packaged Python PE directory table is truncated")
        return u32(start), u32(start + 4)

    entry_point_present = bool(u32(optional + 16))
    tls_rva, tls_directory_size = directory(9)
    tls_callback_count = 0
    if tls_rva or tls_directory_size:
        if not tls_rva or tls_directory_size < tls_size or tls_directory_size > 4096:
            raise ValueError("packaged Python PE TLS directory is invalid")
        tls_start = offset_for(tls_rva, tls_size)
        callback_va = u64(tls_start + callback_field) if pointer_size == 8 else u32(tls_start + callback_field)
        if callback_va:
            if not image_base <= callback_va <= image_base + 0xffffffff:
                raise ValueError("packaged Python PE TLS callback table is invalid")
            callback_rva = callback_va - image_base
            for index in range(33):
                pointer = offset_for(callback_rva + index * pointer_size, pointer_size)
                address = u64(pointer) if pointer_size == 8 else u32(pointer)
                if not address:
                    break
                if not image_base <= address <= image_base + 0xffffffff:
                    raise ValueError("packaged Python PE TLS callback address is invalid")
                offset_for(address - image_base, 1)
                tls_callback_count += 1
            else:
                raise ValueError("packaged Python PE TLS callback count exceeds its limit")

    imports: list[str] = []
    if include_imports:
        import_rva, import_size = directory(1)
        if import_rva or import_size:
            if not import_rva or not 20 <= import_size <= 8192:
                raise ValueError("packaged Python PE import directory is invalid")
            start = offset_for(import_rva, import_size)
            for index in range(min(import_size // 20, 128)):
                descriptor = start + index * 20
                if data[descriptor:descriptor + 20] == b"\0" * 20:
                    break
                name_start = offset_for(u32(descriptor + 12), 1)
                name_end = data.find(b"\0", name_start, min(name_start + 81, len(data)))
                if name_end < 0:
                    raise ValueError("packaged Python PE import name is invalid")
                try:
                    name = data[name_start:name_end].decode("ascii").casefold()
                except UnicodeDecodeError as exc:
                    raise ValueError("packaged Python PE import name is invalid") from exc
                if not _DLL_NAME.fullmatch(name) or name in imports:
                    raise ValueError("packaged Python PE import name is invalid")
                imports.append(name)
            else:
                raise ValueError("packaged Python PE import directory is unterminated")

    delay_rva, delay_size = directory(13)
    delay_names: list[str] = []
    if delay_rva or delay_size:
        if not delay_rva or not 32 <= delay_size <= 4096:
            raise ValueError("packaged Python PE delay-import directory is invalid")
        start = offset_for(delay_rva, delay_size)
        terminated = False
        for index in range(min(delay_size // 32, 32)):
            descriptor = start + index * 32
            if data[descriptor:descriptor + 32] == b"\0" * 32:
                terminated = True
                break
            if u32(descriptor) != 1:
                raise ValueError("packaged Python PE delay-import attributes are unsupported")
            name_start = offset_for(u32(descriptor + 4), 1)
            name_end = data.find(b"\0", name_start, min(name_start + 81, len(data)))
            if name_end < 0:
                raise ValueError("packaged Python PE delay-import name is invalid")
            try:
                name = data[name_start:name_end].decode("ascii")
            except UnicodeDecodeError as exc:
                raise ValueError("packaged Python PE delay-import name is invalid") from exc
            if not _DLL_NAME.fullmatch(name):
                raise ValueError("packaged Python PE delay-import name is invalid")
            if name.casefold() not in {item.casefold() for item in delay_names}:
                delay_names.append(name)
        if not terminated:
            raise ValueError("packaged Python PE delay-import table is unterminated")

    resource_rva, resource_size = directory(2)
    embedded = False
    manifest_resources = []
    if resource_rva or resource_size:
        if not resource_rva or not 16 <= resource_size <= 1024 * 1024:
            raise ValueError("packaged Python PE resource directory is invalid")

        def resource_offset(relative: int, length: int) -> int:
            if relative < 0 or relative + length > resource_size:
                raise ValueError("packaged Python PE resource entry is invalid")
            return offset_for(resource_rva + relative, length)

        def entries(relative: int) -> list[tuple[int, int]]:
            header = resource_offset(relative, 16)
            count = u16(header + 12) + u16(header + 14)
            if count > 128:
                raise ValueError("packaged Python PE resource count exceeds its limit")
            if not count:
                return []
            start = resource_offset(relative + 16, max(count * 8, 1))
            return [(u32(start + index * 8), u32(start + index * 8 + 4)) for index in range(count)]

        for name, pointer in entries(0):
            if name == 24:  # RT_MANIFEST; do not read or emit manifest contents.
                if not pointer & 0x80000000:
                    raise ValueError("packaged Python PE manifest resource is invalid")
                for resource_name, name_pointer in entries(pointer & 0x7FFFFFFF):
                    if not name_pointer & 0x80000000:
                        raise ValueError("packaged Python PE manifest resource is invalid")
                    for _, language_pointer in entries(name_pointer & 0x7FFFFFFF):
                        if language_pointer & 0x80000000:
                            raise ValueError("packaged Python PE manifest resource is invalid")
                        entry = resource_offset(language_pointer, 16)
                        content_rva, content_size = u32(entry), u32(entry + 4)
                        if not 1 <= content_size <= 1024 * 1024:
                            raise ValueError("packaged Python PE manifest size is invalid")
                        content_offset = offset_for(content_rva, content_size)
                        if include_manifest_details:
                            manifest_resources.append((resource_name, hashlib.sha256(
                                data[content_offset:content_offset + content_size]).hexdigest()))
                        embedded = True

    sidecar = runtime.with_name(runtime.name + ".manifest")
    external = False
    try:
        sidecar_info = sidecar.lstat()
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(sidecar_info.st_mode) or stat.S_ISLNK(sidecar_info.st_mode) or not 1 <= sidecar_info.st_size <= 1024 * 1024:
            raise ValueError("packaged Python PE manifest sidecar is invalid")
        external = True
    result = {"delay_import_count": len(delay_names), "delay_imports": sorted(delay_names, key=str.casefold),
            "entry_point_present": entry_point_present, "tls_callback_count": tls_callback_count,
            "embedded_manifest_present": embedded, "external_manifest_present": external,
            "manifest_category": "both" if embedded and external else "embedded" if embedded else "external" if external else "none"}
    if include_manifest_details:
        result["manifest_resources"] = manifest_resources
    if include_imports:
        result["imports"] = sorted(imports)
    if include_exports:
        export_rva, export_size = directory(0)
        if not export_rva or not 40 <= export_size <= 4 * 1024 * 1024:
            raise ValueError("packaged Python PE export directory is invalid")
        export = offset_for(export_rva, 40)
        function_count, name_count = u32(export + 20), u32(export + 24)
        if not 1 <= function_count <= 65536 or not 1 <= name_count <= 65536:
            raise ValueError("packaged Python PE export count is invalid")
        functions = offset_for(u32(export + 28), function_count * 4)
        names = offset_for(u32(export + 32), name_count * 4)
        ordinals = offset_for(u32(export + 36), name_count * 2)
        exported = set()
        for index in range(name_count):
            ordinal = u16(ordinals + index * 2)
            if ordinal >= function_count or not u32(functions + ordinal * 4):
                raise ValueError("packaged Python PE export ordinal is invalid")
            name_rva = u32(names + index * 4)
            start = offset_for(name_rva, 1)
            end = data.find(b"\0", start, min(start + 257, len(data)))
            if end < 0:
                raise ValueError("packaged Python PE export name is invalid")
            offset_for(name_rva, end - start + 1)
            try:
                name = data[start:end].decode("ascii")
            except UnicodeDecodeError as exc:
                raise ValueError("packaged Python PE export name is invalid") from exc
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,255}", name) or name in exported:
                raise ValueError("packaged Python PE export name is invalid")
            exported.add(name)
        certificate_offset, certificate_size = directory(4)
        if (certificate_offset or certificate_size) and (
                certificate_offset < 0x40 or certificate_size < 8 or
                certificate_offset + certificate_size > len(data)):
            raise ValueError("packaged Python PE certificate table is invalid")
        result.update(machine=u16(pe + 4), pe32_plus=magic == 0x20B, dll=bool(u16(pe + 22) & 0x2000),
                      exports=sorted(exported), export_function_count=function_count,
                      certificate_table_present=bool(certificate_size))
    return result


def inspect_packaged_runtime(bundle: Path) -> dict[str, object]:
    bundle = bundle.resolve(strict=True)
    if not (bundle / "omnix-backend.exe").is_file():
        raise ValueError("packaged onedir backend is unavailable")
    return inspect_python_pe(bundle / "_internal" / "python313.dll")


if __name__ == "__main__":
    selected = os.environ.get("OMNIX_LPAC_ONEDIR")
    if not selected:
        raise SystemExit("OMNIX_LPAC_ONEDIR must name the built onedir backend")
    print("LPAC packaged Python PE metadata: " + json.dumps(inspect_packaged_runtime(Path(selected)), sort_keys=True))
