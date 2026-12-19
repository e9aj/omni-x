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
