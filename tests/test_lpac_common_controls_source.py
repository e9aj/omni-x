import xml.etree.ElementTree as ET

import pytest

from scripts.prepare_lpac_cpython_source import without_common_controls_manifest
from scripts import check_lpac_no_dll_manifest as experiment


MANIFEST = b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security><requestedPrivileges><requestedExecutionLevel level="asInvoker" uiAccess="false"/></requestedPrivileges></security>
  </trustInfo>
  <dependency>
    <dependentAssembly>
      <assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls"
                        version="6.0.0.0" processorArchitecture="*" publicKeyToken="6595b64144ccf1df" language="*" />
    </dependentAssembly>
  </dependency>
</assembly>'''


def test_removes_only_exact_dependency():
    updated = without_common_controls_manifest(MANIFEST)
    ns = "{urn:schemas-microsoft-com:asm.v1}"
    assert ET.fromstring(updated).find(ns + "dependency") is None
    assert b'level="asInvoker" uiAccess="false"' in updated
    start = MANIFEST.index(b"<dependency>")
    end = MANIFEST.index(b"</dependency>") + len(b"</dependency>")
    assert updated == MANIFEST[:start] + MANIFEST[end:]


@pytest.mark.parametrize("manifest", [
    MANIFEST.replace(b"Common-Controls", b"Other-Controls"),
    MANIFEST.replace(b"6595b64144ccf1df", b"0000000000000000"),
    MANIFEST.replace(b"</assembly>", b"<dependency/></assembly>"),
    b"<!DOCTYPE assembly>" + MANIFEST,
    b"<!ENTITY test 'value'>" + MANIFEST,
    b"x" * 65537,
])
def test_rejects_unexpected_manifest(manifest):
    with pytest.raises((ValueError, ET.ParseError)):
        without_common_controls_manifest(manifest)


def test_source_image_requires_exact_reviewed_manifest(tmp_path, monkeypatch):
    image = tmp_path / "_socket.pyd"
    image.write_bytes(b"synthetic image")
    manifest = tmp_path / "python.manifest"
    reviewed = without_common_controls_manifest(MANIFEST)
    manifest.write_bytes(reviewed)
    monkeypatch.setattr(experiment, "inspect_python_pe", lambda *_a, **_kw: {
        "machine": 0x8664, "pe32_plus": True, "dll": True, "exports": ["PyInit__socket"],
        "embedded_manifest_present": True, "external_manifest_present": False,
    })
    monkeypatch.setattr(experiment, "_manifest_payload", lambda _: (0, reviewed))
    experiment.validate_image(image, "_socket.pyd", manifest)
    with pytest.raises(ValueError):
        experiment.validate_image(image, "_socket.pyd")
    monkeypatch.setattr(experiment, "_manifest_payload", lambda _: (0, MANIFEST))
    with pytest.raises(ValueError, match="differs"):
        experiment.validate_image(image, "_socket.pyd", manifest)
