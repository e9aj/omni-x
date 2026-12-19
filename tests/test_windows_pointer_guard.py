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
