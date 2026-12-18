"""Fixed, non-content diagnostic categories for packaged LPAC worker failures."""
from __future__ import annotations


_MAX_CAPTURE = 4096


def classify_lpac_boot(stderr: bytes, stdout: bytes, exit_code: int, phase: str) -> dict[str, object]:
    """Return only allowlisted labels/counts; never return worker output or paths."""
    if not isinstance(stderr, bytes) or not isinstance(stdout, bytes):
        raise TypeError("LPAC diagnostics require bounded byte streams")
    sample = stderr[:_MAX_CAPTURE].decode("utf-8", errors="replace").casefold()
    if "failed to load python" in sample or "python313.dll" in sample or "python3.dll" in sample:
        category = "python_runtime_load"
    elif "failed to extract" in sample or "failed to open archive" in sample or "pyimod" in sample:
        category = "bundle_or_archive"
    elif "modulenotfounderror" in sample or "importerror" in sample or "no module named" in sample:
        category = "python_import"
    elif "access is denied" in sample or "winerror 5" in sample or "error 5" in sample:
        category = "access_denied"
    elif "specified module could not be found" in sample or "winerror 126" in sample or "error 126" in sample:
        category = "dependency_load"
    elif "[pyi-" in sample or "pyinstaller" in sample:
        category = "pyinstaller_bootloader"
    else:
        category = "unclassified"
    if stdout.startswith(b'{"type":"error"') or stdout.startswith(b'{"version":'):
        stage = "worker_protocol"
    elif category in {"python_runtime_load", "bundle_or_archive", "pyinstaller_bootloader"}:
        stage = "bootloader"
    elif stdout:
        stage = "unexpected_stdout"
    else:
        stage = "pre_protocol"
    return {"phase": phase if phase in {"launch", "started", "write", "exit", "response"} else "unknown",
            "stage": stage, "stderr_category": category,
            "stderr_bytes": min(len(stderr), _MAX_CAPTURE), "stdout_bytes": min(len(stdout), _MAX_CAPTURE),
            "stderr_at_capture_limit": len(stderr) >= _MAX_CAPTURE,
            "exit_hex": f"0x{exit_code & 0xFFFFFFFF:08x}"}
