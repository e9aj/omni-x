import os
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(os.name != "nt", reason="Windows Authenticode is required")
def test_packaged_python_signature_check_rejects_untrusted_files(tmp_path):
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if not shell:
        pytest.skip("PowerShell is unavailable")
    script = Path(__file__).resolve().parents[1] / "scripts" / "verify_packaged_python_runtime.ps1"
    source, packaged = tmp_path / "source.dll", tmp_path / "packaged.dll"
    source.write_bytes(b"synthetic unsigned source")
    packaged.write_bytes(source.read_bytes())
    command = [shell, "-NoProfile", "-NonInteractive", "-File", str(script), "-SourceRuntime", str(source), "-PackagedRuntime"]
    for target, expected in ((source, "distinct files"), (packaged, "valid Python Software Foundation signature")):
        result = subprocess.run([*command, str(target)], capture_output=True, text=True, timeout=30)
        assert result.returncode != 0 and expected in result.stderr
    assert source.read_bytes() == packaged.read_bytes() == b"synthetic unsigned source"
