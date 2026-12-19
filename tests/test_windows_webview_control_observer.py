from pathlib import Path
import os
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_control_observer_requires_unique_enabled_focusable_input_in_owned_visible_window():
    source = (Path(__file__).resolve().parents[1] / "scripts/measure_windows_webview_control.ps1").read_text(encoding="utf-8")
    native = source.split("public static IntPtr[] VisibleWindows", 1)[1].split("public static bool Close", 1)[0]
    assert "owner != (uint)processId" in native and "!IsWindowVisible(hwnd)" in native
    assert "GetWindowText" not in source
    observer = source.split("while ($timer.ElapsedMilliseconds -lt 90000)", 1)[1].split("if ($null -eq $inputMs)", 1)[0]
    for requirement in ("VisibleWindows($process.Id)", "FromHandle($hwnd)",
                        "Get-OmnixAccessibleInput -Window $window -Name 'WebView control input'",
                        "$readyWindows.Count -gt 1", "$readyWindows.Count -eq 1"):
        assert requirement in observer
    assert "SendInput" not in source
    assert "Close($controlWindow, $process.Id)" in source
    assert "Test-OmnixWebViewUserDataDirectory" in source


def test_product_and_control_share_strict_accessible_input_observation():
    helper = (ROOT / "scripts/windows_accessible_input.ps1").read_text(encoding="utf-8")
    product = (ROOT / "scripts/measure_windows_process_cold_startup.ps1").read_text(encoding="utf-8")
    assert "Add-Type -AssemblyName UIAutomationTypes" in helper
    for requirement in ("ControlType]::Edit", "ControlType]::Document", "$current.IsKeyboardFocusable",
                        "$current.Name -ceq $Name", "$inputs.Count -ne 1", "$current.IsEnabled", "$current.IsOffscreen"):
        assert requirement in helper
    assert "Get-OmnixAccessibleInput -Window $window -Name 'Message OMNI-X'" in product


@pytest.mark.skipif(os.name != "nt" or not shutil.which("pwsh"), reason="Windows PowerShell UI Automation required")
def test_accessible_input_observer_synthetic_controls():
    result = subprocess.run(["pwsh", "-NoProfile", "-File", str(ROOT / "scripts/test_windows_accessible_input.ps1")],
                            capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, result.stderr
    assert "synthetic checks passed" in result.stdout
