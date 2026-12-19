import os
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(os.name != "nt" or not shutil.which("powershell"), reason="Windows path semantics required")
def test_webview_data_directory_is_exact_or_fixed_browser_child():
    helper = Path(__file__).resolve().parents[1] / "scripts" / "windows_webview_udf.ps1"
    command = r'''
. $env:OMNIX_TEST_HELPER
$expected = 'C:\synthetic fixture\webview'
$cases = @(
  @('browser.exe --user-data-dir="C:\synthetic fixture\webview"', $true),
  @('browser.exe --user-data-dir="C:\synthetic fixture\webview\EBWebView"', $true),
  @('browser.exe --user-data-dir="C:\synthetic fixture\webview-other"', $false),
  @('browser.exe --user-data-dir="C:\synthetic fixture\webview\other"', $false),
  @('browser.exe --user-data-dir="C:\synthetic fixture\webview\..\webview"', $false),
  @('browser.exe --user-data-dir="C:\foreign\EBWebView"', $false),
  @('browser.exe --other-user-data-dir="C:\synthetic fixture\webview"', $false),
  @('browser.exe --user-data-dir=relative', $false)
)
foreach ($case in $cases) {
  if ((Test-OmnixWebViewUserDataDirectory $case[0] $expected) -ne $case[1]) { exit 1 }
}
if (-not (Test-OmnixWebViewUserDataDirectory 'browser.exe --user-data-dir=C:\synthetic\webview' 'C:\synthetic\webview')) { exit 1 }
'''
    result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
                            env={**os.environ, "OMNIX_TEST_HELPER": str(helper)}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
