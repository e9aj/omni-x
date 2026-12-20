import struct
from types import SimpleNamespace

import pytest

from scripts.lpac_import_symbols import import_symbols
from scripts.lpac_loader_images import (manifest_differential_images, without_common_controls_dependency,
                                        without_entry_point, without_manifest_resource)
from scripts import check_packaged_lpac_runtime_execute as diagnostic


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


def test_symbol_comparison_reports_exact_index_and_removes_only_its_manifest(tmp_path, monkeypatch):
    internal = tmp_path / "_internal"
    internal.mkdir()
    (internal / "python313.dll").write_bytes(image())
    monkeypatch.setattr(diagnostic.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0))

    class Worker:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def wait(self, timeout):
            return 0x10000000 + 4 + 1

    monkeypatch.setattr(diagnostic, "LpacWorker", Worker)
    assert diagnostic.check_import_symbols(tmp_path, tmp_path / "probe.exe", {}) == (
        "import kernel32.dll export #42: access denied inside LPAC")
    manifest = internal / "omnix-lpac-import-symbols.txt"
    assert not manifest.exists()
    manifest.write_text("existing owner content", encoding="ascii")
    with pytest.raises(FileExistsError):
        diagnostic.check_import_symbols(tmp_path, tmp_path / "probe.exe", {})
    assert manifest.read_text(encoding="ascii") == "existing owner content"


def test_symbol_comparison_requires_successful_host_control(tmp_path, monkeypatch):
    internal = tmp_path / "_internal"
    internal.mkdir()
    (internal / "python313.dll").write_bytes(image())
    monkeypatch.setattr(diagnostic.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=1))
    assert diagnostic.check_import_symbols(tmp_path, tmp_path / "probe.exe", {}) == (
        "import symbol host positive control inconclusive")
    assert not (internal / "omnix-lpac-import-symbols.txt").exists()


def test_entry_point_copy_changes_only_the_entry_field():
    data = image()
    struct.pack_into("<I", data, 0x98 + 16, 0x1234)
    modified = without_entry_point(bytes(data))
    assert modified[:0x98 + 16] == data[:0x98 + 16]
    assert modified[0x98 + 16:0x98 + 20] == bytes(4)
    assert modified[0x98 + 20:] == data[0x98 + 20:]
    with pytest.raises(ValueError, match="no entry point"):
        without_entry_point(modified)
    with pytest.raises(ValueError, match="invalid"):
        without_entry_point(b"not a PE image")


def test_entry_point_comparison_preserves_existing_files(tmp_path, monkeypatch):
    internal = tmp_path / "_internal"
    internal.mkdir()
    data = image()
    struct.pack_into("<I", data, 0x98 + 16, 0x1234)
    (internal / "python313.dll").write_bytes(data)
    existing = internal / "omnix-python-no-entry.dll"
    existing.write_bytes(b"existing content")
    with pytest.raises(FileExistsError):
        diagnostic.check_entry_point(tmp_path, tmp_path / "probe.exe", {})
    assert existing.read_bytes() == b"existing content"
    assert not (internal / "omnix-python-control.dll").exists()
    assert (internal / "python313.dll").read_bytes() == data


def test_manifest_comparison_removes_only_the_resource_index_entry():
    data = image()
    optional = 0x98
    struct.pack_into("<II", data, optional + 112 + 16, 0x1200, 48)
    root = 0x400
    struct.pack_into("<H", data, root + 14, 3)
    for index, resource in enumerate((10, 24, 30)):
        struct.pack_into("<II", data, root + 16 + index * 8, resource, 0x80000000 + index * 16)
    modified = without_manifest_resource(bytes(data))
    assert struct.unpack_from("<H", modified, root + 14)[0] == 2
    assert [struct.unpack_from("<I", modified, root + 16 + i * 8)[0] for i in range(2)] == [10, 30]
    assert modified[:root] == data[:root] and modified[root + 40:] == data[root + 40:]
    with pytest.raises(ValueError, match="manifest"):
        without_manifest_resource(modified)


def manifest_image(xml: bytes) -> bytes:
    data = image()
    data.extend(bytes(0x1200 - len(data)))
    struct.pack_into("<IIII", data, 0x98 + 0xF0 + 8, 0x1000, 0x1000, 0x1000, 0x200)
    struct.pack_into("<II", data, 0x98 + 112 + 16, 0x1200, 0x800)
    root = 0x400
    for offset, ident, pointer in ((0, 24, 0x80000020), (0x20, 2, 0x80000040), (0x40, 1033, 0x60)):
        struct.pack_into("<H", data, root + offset + 14, 1)
        struct.pack_into("<II", data, root + offset + 16, ident, pointer)
    struct.pack_into("<II", data, root + 0x60, 0x1300, len(xml))
    data[0x500:0x500 + len(xml)] = xml
    return bytes(data)


def test_common_controls_comparison_preserves_other_manifest_and_image_bytes():
    xml = (b'<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">'
           b'<dependency><dependentAssembly><assemblyIdentity name="Other" /></dependentAssembly></dependency>'
           b'<dependency><dependentAssembly><assemblyIdentity name="Microsoft.Windows.Common-Controls" '
           b'version="6.0.0.0" /></dependentAssembly></dependency></assembly>')
    original = manifest_image(xml)
    modified = without_common_controls_dependency(original)
    assert len(modified) == len(original)
    assert modified[:0x500] == original[:0x500] and modified[0x500 + len(xml):] == original[0x500 + len(xml):]
    assert b'name="Other"' in modified and b"Common-Controls" not in modified
    assert b"Common-Controls" in original
    from xml.etree import ElementTree
    ElementTree.fromstring(modified[0x500:0x500 + len(xml)])


@pytest.mark.parametrize("xml", [
    b'<assembly xmlns="urn:schemas-microsoft-com:asm.v1"/>',
    b'<!DOCTYPE assembly [<!ENTITY x "test">]><assembly>&x;</assembly>',
    b'<assembly xmlns="urn:schemas-microsoft-com:asm.v1"><dependency><dependentAssembly>',
    (b'<assembly xmlns="urn:schemas-microsoft-com:asm.v1">' +
     b'<dependency><dependentAssembly><assemblyIdentity name="Microsoft.Windows.Common-Controls" />'
     b'</dependentAssembly></dependency>' * 2 + b'</assembly>'),
])
def test_common_controls_comparison_rejects_ambiguous_or_invalid_manifest(xml):
    with pytest.raises(ValueError):
        without_common_controls_dependency(manifest_image(xml))


def test_common_controls_comparison_preserves_existing_copy(tmp_path):
    internal = tmp_path / "_internal"
    internal.mkdir()
    xml = (b'<assembly xmlns="urn:schemas-microsoft-com:asm.v1"><dependency><dependentAssembly>'
           b'<assemblyIdentity name="Microsoft.Windows.Common-Controls" /></dependentAssembly></dependency></assembly>')
    original = manifest_image(xml)
    (internal / "python313.dll").write_bytes(original)
    existing = internal / "omnix-python-no-common-controls.dll"
    existing.write_bytes(b"existing content")
    with pytest.raises(FileExistsError):
        diagnostic.check_common_controls_dependency(tmp_path, tmp_path / "probe.exe", {})
    assert existing.read_bytes() == b"existing content"
    assert (internal / "python313.dll").read_bytes() == original


DIFFERENTIAL_MANIFEST = b'''<?xml version="1.0" encoding="UTF-8"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges>
    <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
  </requestedPrivileges></security></trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1"><application>
    <supportedOS Id="{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}"/>
  </application></compatibility>
  <application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings>
    <longPathAware xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">true</longPathAware>
  </windowsSettings></application>
  <dependency><dependentAssembly><assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls"
    version="6.0.0.0" processorArchitecture="*" publicKeyToken="6595b64144ccf1df" language="*"/>
  </dependentAssembly></dependency>
</assembly>'''


def test_manifest_differentials_change_only_declared_sections():
    import xml.etree.ElementTree as ET
    original = manifest_image(DIFFERENTIAL_MANIFEST)
    base = without_common_controls_dependency(original)
    variants = manifest_differential_images(original)
    removed = {"no-trust": {"no-trust"}, "no-compat": {"no-compat"}, "no-settings": {"no-settings"},
               "no-trust-compat": {"no-trust", "no-compat"},
               "no-trust-settings": {"no-trust", "no-settings"},
               "no-compat-settings": {"no-compat", "no-settings"},
               "minimal": {"no-trust", "no-compat", "no-settings"}}
    assert set(variants) == set(removed)
    tags = {"no-trust": b"requestedExecutionLevel", "no-compat": b"supportedOS", "no-settings": b"longPathAware"}
    for label, image in variants.items():
        assert len(image) == len(base)
        assert image[:0x500] == base[:0x500] and image[0x500 + len(DIFFERENTIAL_MANIFEST):] == base[0x500 + len(DIFFERENTIAL_MANIFEST):]
        root = ET.fromstring(image[0x500:0x500 + len(DIFFERENTIAL_MANIFEST)])
        assert root.tag == "{urn:schemas-microsoft-com:asm.v1}assembly"
        for other, marker in tags.items():
            assert (marker in image) == (other not in removed[label])
        if label == "minimal":
            assert root.find("{urn:schemas-microsoft-com:asm.v1}assemblyIdentity") is not None
    assert b"Common-Controls" in original and original == manifest_image(DIFFERENTIAL_MANIFEST)


@pytest.mark.parametrize("xml", [
    DIFFERENTIAL_MANIFEST.replace(b'asInvoker', b'requireAdministrator'),
    DIFFERENTIAL_MANIFEST.replace(b'>true<', b'>false<'),
    DIFFERENTIAL_MANIFEST.replace(b'<supportedOS ', b'<unknown '),
    DIFFERENTIAL_MANIFEST.replace(b'</assembly>', b'<unexpected/></assembly>'),
    DIFFERENTIAL_MANIFEST.replace(b'<assembly xmlns=', b'<!DOCTYPE assembly [<!ENTITY x "bad">]><assembly xmlns='),
])
def test_manifest_differentials_reject_unexpected_input(xml):
    with pytest.raises(ValueError):
        manifest_differential_images(manifest_image(xml))


def test_manifest_differentials_require_host_control_and_clean_only_owned_copies(tmp_path, monkeypatch):
    internal = tmp_path / "_internal"
    internal.mkdir()
    original = manifest_image(DIFFERENTIAL_MANIFEST)
    (internal / "python313.dll").write_bytes(original)
    calls = []
    class HostResult:
        returncode = 1
    def host(*args, **kwargs):
        calls.append(args)
        return HostResult()
    monkeypatch.setattr(diagnostic.subprocess, "run", host)
    monkeypatch.setattr(diagnostic, "LpacWorker", lambda *a, **k: pytest.fail("LPAC ran without a positive control"))
    result = diagnostic.check_manifest_differentials(tmp_path, tmp_path / "probe.exe", {})
    assert result.count("host positive control inconclusive") == 7 and len(calls) == 7
    assert list(internal.iterdir()) == [internal / "python313.dll"]
    existing = internal / "omnix-python-no-trust.dll"
    existing.write_bytes(b"existing fixture")
    with pytest.raises(FileExistsError):
        diagnostic.check_manifest_differentials(tmp_path, tmp_path / "probe.exe", {})
    assert existing.read_bytes() == b"existing fixture"
    assert (internal / "python313.dll").read_bytes() == original


def test_activation_context_checks_only_host_valid_resources(monkeypatch, tmp_path):
    from types import SimpleNamespace
    calls = []
    def host(args, **_kwargs):
        return SimpleNamespace(returncode=0 if args[1] == "runtime-actctx-2" else 72)
    class Worker:
        def __init__(self, _probe, args, **kwargs):
            calls.append((args, kwargs))
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            pass
        def wait(self, _timeout):
            return 71
    monkeypatch.setattr(diagnostic.subprocess, "run", host)
    monkeypatch.setattr(diagnostic, "LpacWorker", Worker)
    result = diagnostic.check_activation_context(tmp_path / "probe.exe", {})
    assert "resource 2 host created, LPAC access denied" in result
    assert len(calls) == 1 and calls[0][0] == ("runtime-actctx-2", "python313.dll")


def test_manifest_differentials_report_fixed_loader_categories(tmp_path, monkeypatch):
    from types import SimpleNamespace
    internal = tmp_path / "_internal"
    internal.mkdir()
    original = manifest_image(DIFFERENTIAL_MANIFEST)
    (internal / "python313.dll").write_bytes(original)
    monkeypatch.setattr(diagnostic.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0))
    codes = iter((84, 85, 86, 87, 80, 83, 0))
    class Worker:
        def __init__(self, *_args, **_kwargs):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            pass
        def wait(self, _timeout):
            return next(codes)
    monkeypatch.setattr(diagnostic, "LpacWorker", Worker)
    result = diagnostic.check_manifest_differentials(tmp_path, tmp_path / "probe.exe", {})
    for label in ("side-by-side configuration failed", "invalid image format", "invalid parameter",
                  "image hash verification failed", "access denied", "other failure", "loaded"):
        assert label in result
    assert list(internal.iterdir()) == [internal / "python313.dll"]
    assert (internal / "python313.dll").read_bytes() == original


def test_manifest_differentials_reject_unknown_lpac_result(tmp_path, monkeypatch):
    from types import SimpleNamespace
    internal = tmp_path / "_internal"
    internal.mkdir()
    (internal / "python313.dll").write_bytes(manifest_image(DIFFERENTIAL_MANIFEST))
    monkeypatch.setattr(diagnostic.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0))
    class Worker:
        def __init__(self, *_args, **_kwargs):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            pass
        def wait(self, _timeout):
            return 123
    monkeypatch.setattr(diagnostic, "LpacWorker", Worker)
    with pytest.raises(ValueError, match="unrecognised manifest differential"):
        diagnostic.check_manifest_differentials(tmp_path, tmp_path / "probe.exe", {})
    assert list(internal.iterdir()) == [internal / "python313.dll"]


def test_external_activation_uses_exact_validated_bytes_and_host_controls(tmp_path, monkeypatch):
    from types import SimpleNamespace
    internal = tmp_path / "_internal"
    internal.mkdir()
    original = manifest_image(DIFFERENTIAL_MANIFEST)
    (internal / "python313.dll").write_bytes(original)
    seen = []
    file_controls = []
    def host(args, **_kwargs):
        if args[1:] == ["runtime-actctx-file-control", "minimal"]:
            file_controls.append("host")
            assert (internal / "omnix-lpac-minimal.manifest").read_bytes() == diagnostic.MINIMAL_CONTROL_MANIFEST
            return SimpleNamespace(returncode=1000)
        seen.append((args[1:], (internal / args[2]).read_bytes()))
        return SimpleNamespace(returncode=0 if not args[2].endswith("original.manifest") else 73)
    class Worker:
        def __init__(self, _probe, args, **_kwargs):
            if args == ("runtime-actctx-file-control", "minimal"):
                file_controls.append("lpac")
                assert (internal / "omnix-lpac-minimal.manifest").read_bytes() == diagnostic.MINIMAL_CONTROL_MANIFEST
                self.file_control = True
                return
            self.file_control = False
            assert args[0] == "runtime-actctx-external"
            assert args[1] in {"omnix-lpac-no-controls.manifest", "omnix-lpac-minimal.manifest"}
            self.minimal = args[1] == "omnix-lpac-minimal.manifest"
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            pass
        def wait(self, _timeout):
            if self.file_control:
                return 1011
            return 0 if self.minimal else 71
    monkeypatch.setattr(diagnostic.subprocess, "run", host)
    monkeypatch.setattr(diagnostic, "LpacWorker", Worker)
    result = diagnostic.check_external_activation_context(tmp_path, tmp_path / "probe.exe", {})
    assert seen[0][1] == DIFFERENTIAL_MANIFEST
    assert b"Common-Controls" not in seen[1][1]
    import xml.etree.ElementTree as ET
    minimal = ET.fromstring(seen[2][1])
    assert minimal.tag == "{urn:schemas-microsoft-com:asm.v1}assembly"
    assert [child.tag for child in minimal] == ["{urn:schemas-microsoft-com:asm.v1}assemblyIdentity"]
    assert seen[2][1] == diagnostic.MINIMAL_CONTROL_MANIFEST
    assert "host side-by-side configuration failed" in result
    assert "host created, LPAC access denied" in result
    assert "omnix-lpac-minimal.manifest host created, LPAC created" in result
    assert file_controls == ["host", "lpac"]
    assert "minimal manifest file/context: host=created lpac=read_allowed default=access_denied explicit_directory=access_denied" in result
    assert list(internal.iterdir()) == [internal / "python313.dll"]
    assert (internal / "python313.dll").read_bytes() == original
