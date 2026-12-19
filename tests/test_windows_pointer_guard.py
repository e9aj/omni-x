from pathlib import Path


def test_packaged_pointer_events_use_window_ownership_guard():
    source = (Path(__file__).resolve().parents[1] / "scripts/windows_ui_brain_journey.ps1").read_text(encoding="utf-8")
    assert "::mouse_event(" not in source
    assert source.count("::ClickVerifiedWindow($WindowHandle)") == 11
    guard = source.split("public static bool ClickVerifiedWindow", 1)[1].split("[DllImport", 1)[0]
    assert "WindowFromPoint(point)" in guard
    assert "GetAncestor(hit, 2) != expected" in guard
    assert "GetForegroundWindow() != expected" in guard
    assert guard.index("GetForegroundWindow() != expected") < guard.index("SendInput(")


def test_packaged_keyboard_uses_foreground_bound_input():
    source = (Path(__file__).resolve().parents[1] / "scripts/windows_ui_brain_journey.ps1").read_text(encoding="utf-8")
    assert "::SendWait(" not in source
    assert "Send-DesktopKeys($promptName)" not in source
    assert source.count("Send-DesktopText($promptName)") == 2
    assert "::SendControlHome($WindowHandle)" in source
    assert "::SendUnicodeText($text, $WindowHandle)" in source


def test_reviewed_import_actions_use_exact_accessible_control_without_pointer_input():
    source = (Path(__file__).resolve().parents[1] / "scripts/windows_ui_brain_journey.ps1").read_text(encoding="utf-8")
    helper = source.split("function Invoke-VerifiedAccessibleButton", 1)[1].split("function Invoke-DesktopButton", 1)[0]
    assert "Refresh-DesktopWindow" in helper
    assert "$button.Current.Name -cne $name" in helper
    assert "$button.Current.IsOffscreen" in helper
    assert "Assert-DesktopForeground" in helper
    assert "GetForegroundWindow() -ne $WindowHandle" in helper
    assert helper.count("$action.Invoke()") == 1
    assert "SendInput" not in helper and "ClickVerifiedWindow" not in helper
    for name in ("Confirm local conversation import", "Confirm complete-file import"):
        assert f"Invoke-VerifiedAccessibleButton '{name}'" in source
        assert f"Invoke-DesktopButton '{name}' -ForcePointer" not in source


def test_edit_fallback_requires_native_mismatch_before_any_synthetic_input():
    source = (Path(__file__).resolve().parents[1] / "scripts/windows_ui_brain_journey.ps1").read_text(encoding="utf-8")
    preflight = source.split("public static string PointerPreflight", 1)[1].split("public static bool ClickVerifiedWindow", 1)[0]
    assert "GetForegroundWindow() != expected" in preflight
    assert "GetAncestor(hit, 2) != expected" in preflight
    assert "SendInput" not in preflight
    edit = source.split("function Set-DesktopValueWithKeyboard", 1)[1].split("function Set-DesktopPasswordInput", 1)[0]
    fallback = edit.index("Set-DesktopSemanticValue")
    assert edit.count("Set-DesktopSemanticValue") == 1
    assert edit.index("PointerPreflight") < fallback < edit.index("SetCursorPos")
    assert "if ($preflight -in @('foreground-mismatch', 'root-mismatch'))" in edit
    assert edit.index("ClickVerifiedWindow") < edit.index("SendSelectAll") < edit.index("SendUnicodeText")
    assert "observed='" not in edit


def test_semantic_edit_is_unique_non_password_and_exactly_read_back():
    source = (Path(__file__).resolve().parents[1] / "scripts/windows_ui_brain_journey.ps1").read_text(encoding="utf-8")
    helper = source.split("function Get-VerifiedDesktopValuePattern", 1)[1].split("function Set-DesktopValueWithKeyboard", 1)[0]
    for requirement in ("FromHandle($WindowHandle)", "$root.FindAll", "$matches.Count -ne 1",
                        "$current.Name -cne $name", "$current.IsEnabled", "$current.IsOffscreen",
                        "$current.IsPassword", "$pattern.Current.IsReadOnly", "$pattern.Current.Value -ceq $value"):
        assert requirement in helper
    assert "SendInput" not in helper and "ClickVerifiedWindow" not in helper


def test_button_pointer_requires_exact_accessible_control_hit():
    source = (Path(__file__).resolve().parents[1] / "scripts/windows_ui_brain_journey.ps1").read_text(encoding="utf-8")
    guard = source.split("function Assert-DesktopPointerControl", 1)[1].split("function Find-DesktopControlAfterRefresh", 1)[0]
    assert "AutomationElement]::FromPoint" in guard
    assert "Automation]::Compare($hit, $element)" in guard
    assert "Automation]::Compare($hit, $window)" in guard
    assert "throw" in guard and "SendInput" not in guard
    activation = source.split("function Invoke-DesktopButton", 1)[1]
    assert activation.index('Assert-DesktopPointerControl $button $point "button: $name"') < activation.index("::SetCursorPos")
    assert activation.index('Assert-DesktopForeground "accessible navigation or action: $name"') < activation.index("$invokePattern.Invoke()")
