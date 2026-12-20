import shutil
import subprocess
from pathlib import Path

import pytest


POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "windows_webview_native_markers.ps1"
pytestmark = pytest.mark.skipif(not POWERSHELL, reason="PowerShell is unavailable")


def quote(value: Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def summarise(log: Path) -> str:
    command = (
        "$ErrorActionPreference='Stop'; . " + quote(SCRIPT) + "; "
        "$m=Get-OmnixTracedNativeMarkers -LogPath " + quote(log) + " -ProcessId 123; "
        "Format-OmnixTracedNativeMarkers -Markers $m"
    )
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_exact_traced_process_markers_only_and_no_private_text(tmp_path):
    log = tmp_path / "supervisor.log"
    log.write_text(
        "pid=123 setup entered elapsed_ms=12\n"
        "pid=123 window build started elapsed_ms=20\n"
        "pid=123 window build completed hidden elapsed_ms=420\n"
        "pid=123 main page load started elapsed_ms=100\n"
        "pid=123 main page load finished elapsed_ms=480\n"
        "pid=123 frontend animation frame elapsed_ms=490\n"
        "pid=123 frontend chat composer ready elapsed_ms=510\n"
        "pid=999 window build started elapsed_ms=1\n"
        "pid=123 startup failed: private-sensitive-text C:\\private\n",
        encoding="utf-8",
    )
    output = summarise(log)
    assert "builder_start_ms=20 builder_complete_ms=420 builder_duration_ms=400" in output
    assert "page_start_ms=100 page_finish_ms=480 page_duration_ms=380" in output
    assert "frontend_frame_ms=490 frontend_chat_ms=510 frame_to_chat_ms=20" in output
    assert "private" not in output and "123" not in output


def test_duplicate_out_of_range_and_unordered_markers_are_not_durations(tmp_path):
    log = tmp_path / "supervisor.log"
    log.write_text(
        "pid=123 window build started elapsed_ms=50\n"
        "pid=123 window build started elapsed_ms=60\n"
        "pid=123 window build completed hidden elapsed_ms=100\n"
        "pid=123 main page load started elapsed_ms=300\n"
        "pid=123 main page load finished elapsed_ms=200\n"
        "pid=123 frontend animation frame elapsed_ms=120001\n",
        encoding="utf-8",
    )
    output = summarise(log)
    assert "builder_start_ms=unavailable" in output
    assert "builder_duration_ms=unavailable" in output
    assert "page_duration_ms=unordered" in output
    assert "frontend_frame_ms=unavailable" in output


def test_missing_or_oversized_log_is_unavailable(tmp_path):
    log = tmp_path / "supervisor.log"
    assert "setup_ms=unavailable" in summarise(log)
    log.write_bytes(b"pid=123 setup entered elapsed_ms=1\n" + b"x" * 1048576)
    assert "setup_ms=unavailable" in summarise(log)
