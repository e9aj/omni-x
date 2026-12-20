import shutil
import subprocess
from pathlib import Path

import pytest


POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "summarise_windows_startup_phases.ps1"
pytestmark = pytest.mark.skipif(not POWERSHELL, reason="PowerShell is unavailable")


def run_summary(extra: str) -> subprocess.CompletedProcess[str]:
    path = str(SCRIPT).replace("'", "''")
    command = (
        f"& '{path}' -ColdInputMs 8000 -HiddenWebviewMs 7000 -BuilderStartMs 100 "
        "-BackendSpawnMs 7500 -WarmInputMs 1200 "
        "-RoleOffsets @('browser=800','gpu-process=4000','renderer=6000') " + extra
    )
    return subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True, text=True, timeout=30, check=False,
    )


def test_phase_summary_keeps_native_and_navigation_clocks_separate():
    result = run_summary(
        "-FrontendFrameMs 7200 -FrontendChatMs 7700 -PageResponseEndMs 30 "
        "-PageDomContentLoadedMs 90 -PageFirstFrameMs 120 "
        "-BuilderUiThreadCpuMs 15 -BuilderDesktopCpuMs 70 -BuilderSystemBusyPercent 42"
    )
    assert result.returncode == 0, result.stderr
    assert "hidden_builder_duration_ms=6900" in result.stdout
    assert "builder_to_frontend_frame_ms=200 frontend_frame_to_chat_ms=500" in result.stdout
    assert "response_to_dom_ms=60 dom_to_frame_ms=30" in result.stdout
    assert "ui_thread_ms=15 desktop_process_ms=70 system_busy_percent=42" in result.stdout


def test_native_page_load_uses_launch_clock_and_reports_unordered_markers():
    result = run_summary("-NativePageStartMs 7100 -NativePageFinishMs 7400")
    assert result.returncode == 0, result.stderr
    assert "start_ms=7100 finish_ms=7400 load_duration_ms=300 builder_to_page_finish_ms=400" in result.stdout
    unordered = run_summary("-NativePageStartMs 7400 -NativePageFinishMs 7100")
    assert unordered.returncode == 0, unordered.stderr
    assert "load_duration_ms=unordered" in unordered.stdout


def test_phase_summary_preserves_unavailable_and_unordered_observations():
    result = run_summary("-FrontendFrameMs 6500 -FrontendChatMs 7700")
    assert result.returncode == 0, result.stderr
    assert "builder_to_frontend_frame_ms=unordered" in result.stdout
    assert "response_end_ms=unavailable" in result.stdout
    assert "ui_thread_ms=unavailable" in result.stdout


@pytest.mark.parametrize("extra", [
    "-FrontendFrameMs 8000 -FrontendChatMs 7000",
    "-PageResponseEndMs 30 -PageDomContentLoadedMs 20 -PageFirstFrameMs 50",
    "-PageResponseEndMs 30",
    "-BuilderSystemBusyPercent 101",
    "-BuilderUiThreadCpuMs -2",
])
def test_phase_summary_rejects_invalid_diagnostics(extra):
    assert run_summary(extra).returncode != 0
