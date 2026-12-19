from pathlib import Path


def test_control_observer_requires_unique_enabled_focusable_input_in_owned_visible_window():
    source = (Path(__file__).resolve().parents[1] / "scripts/measure_windows_webview_control.ps1").read_text(encoding="utf-8")
    native = source.split("public static IntPtr[] VisibleWindows", 1)[1].split("public static bool Close", 1)[0]
    assert "owner != (uint)processId" in native and "!IsWindowVisible(hwnd)" in native
    assert "GetWindowText" not in source
    observer = source.split("while ($timer.ElapsedMilliseconds -lt 90000)", 1)[1].split("if ($null -eq $inputMs)", 1)[0]
    assert "ControlType]::Edit" in source
    assert "ControlType]::Document" in source
    assert "$current.IsKeyboardFocusable" in source
    for requirement in ("VisibleWindows($process.Id)", "FromHandle($hwnd)",
                        "$inputs.Count -eq 1", "$inputs[0].Current.Name -ceq 'WebView control input'",
                        "$inputs[0].Current.IsEnabled", "-not $inputs[0].Current.IsOffscreen",
                        "$readyWindows.Count -gt 1", "$readyWindows.Count -eq 1"):
        assert requirement in observer
    assert "SendInput" not in source
    assert "Close($controlWindow, $process.Id)" in source
    assert "Test-OmnixWebViewUserDataDirectory" in source
