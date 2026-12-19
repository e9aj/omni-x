"""The optional hosted experiment never changes a product runtime in place."""
from pathlib import Path

import pytest

from scripts.check_lpac_experimental_core import diagnostic_category, make_experimental_copy
from scripts.prepare_lpac_cpython_source import remove_common_controls_dependency


MANIFEST = b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security><requestedPrivileges><requestedExecutionLevel level="asInvoker" uiAccess="false"/></requestedPrivileges></security>
  </trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1"><application><supportedOS Id="example"/></application></compatibility>
  <application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings><longPathAware xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">true</longPathAware></windowsSettings></application>
  <dependency>
    <dependentAssembly>
      <assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls" version="6.0.0.0" processorArchitecture="*" publicKeyToken="6595b64144ccf1df" language="*" />
    </dependentAssembly>
  </dependency>
</assembly>
'''


@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
def test_only_exact_dependency_is_removed(newline):
    original = MANIFEST.replace(b"\n", newline)
    updated = remove_common_controls_dependency(original)
    start = original.index(b"  <dependency>")
    end = original.index(b"</dependency>", start) + len(b"</dependency>") + len(newline)
    assert updated == original[:start] + original[end:]
    assert b'asInvoker' in updated and b'longPathAware' in updated


@pytest.mark.parametrize("original", [
    MANIFEST.replace(b"asInvoker", b"requireAdministrator"),
    MANIFEST.replace(b"Microsoft.Windows.Common-Controls", b"Other-Assembly"),
    MANIFEST.replace(b"uiAccess=\"false\"", b"uiAccess=\"true\""),
    MANIFEST.replace(b"<supportedOS", b"<otherOS"),
    MANIFEST.replace(b"</dependency>", b"</dependency><dependency/>"),
])
def test_unexpected_manifest_is_rejected(original):
    with pytest.raises(ValueError):
        remove_common_controls_dependency(original)


def test_copy_is_new_and_original_is_untouched(tmp_path: Path):
    bundle = tmp_path / "product"
    internal = bundle / "_internal"
    internal.mkdir(parents=True)
    (bundle / "omnix-backend.exe").write_bytes(b"synthetic executable")
    original = internal / "python313.dll"
    original.write_bytes(b"signed original fixture")
    (internal / "other.bin").write_bytes(b"unchanged")
    core = tmp_path / "experimental.dll"
    core.write_bytes(b"experimental fixture")
    destination = tmp_path / "copy"
    before, experimental = make_experimental_copy(bundle, core, destination)
    assert before != experimental
    assert original.read_bytes() == b"signed original fixture"
    assert (destination / "_internal/python313.dll").read_bytes() == core.read_bytes()
    assert (destination / "_internal/other.bin").read_bytes() == b"unchanged"
    with pytest.raises(ValueError):
        make_experimental_copy(bundle, core, destination)
    with pytest.raises(ValueError):
        make_experimental_copy(bundle, core, bundle / "copy")
    with pytest.raises(ValueError, match="must differ"):
        make_experimental_copy(bundle, original, tmp_path / "unchanged-copy")
    assert not (tmp_path / "unchanged-copy").exists()


def test_diagnostics_never_return_raw_output():
    assert diagnostic_category(b'private path "stderr_category": "dependency_load"') == "dependency_load"
    assert diagnostic_category(b'"stderr_category": "private data"') == "unavailable"


def test_hosted_build_uses_the_single_verified_interpreter():
    script = (Path(__file__).resolve().parents[1] / "scripts/run_lpac_cpython_experiment.ps1").read_text(encoding="utf-8")
    assert "$python = & python -c 'import sys; print(sys.executable)'" in script
    assert "$python -isnot [string]" in script
    assert "Test-Path -LiteralPath $python -PathType Leaf" in script
    assert "(Get-Command python -CommandType Application).Source" not in script
