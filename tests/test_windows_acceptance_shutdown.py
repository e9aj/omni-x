from pathlib import Path


def test_packaged_shutdown_requests_only_the_exact_visible_window():
    workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/desktop.yml").read_text(encoding="utf-8")
    guard = workflow.split("public static bool RequestExactClose", 1)[1].split("return PostMessageW", 1)[0]
    assert "FindVisibleProcessWindow(processId, expectedTitle)" in guard
    assert "owner != (uint)processId || !IsWindowVisible(hwnd)" in guard
    for start, end, deadline in (
        ("$shutdownCloseAccepted =", "OMNI-X did not shut down gracefully", "WaitForExit(15000)"),
        ("if ($desktop.HasExited) { throw 'Application exited before stalled-chat shutdown'",
         "OMNI-X did not shut down during stalled chat", "WaitForExit(20000)"),
    ):
        journey = workflow.split(start, 1)[1].split(end, 1)[0]
        if start.startswith("$shutdown"):
            journey = start + journey
        assert "[OmnixInputWindow]::RequestExactClose($desktop.Id, 'OMNI-X')" in journey
        assert deadline in journey
        assert "CloseMainWindow" not in journey
