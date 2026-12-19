"""Read actual packaged LPAC worker image mitigations before Python starts.

The launcher verifies the LPAC token and owned Job Object before capturing
fixed policy bits from the suspended process. No worker request is sent.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from omnix.windows_lpac_worker import LpacUnavailable, LpacWorker


_SAFE_LAUNCH_FAILURES = {
    "Windows LPAC profile could not be created": "profile_create",
    "Windows LPAC profile SID could not be read": "profile_sid",
    "Windows LPAC profile folder is unavailable": "profile_folder",
    "Windows LPAC profile folder did not match its disposable identity": "profile_identity",
    "LPAC bundle entry is unavailable": "bundle_entry",
    "LPAC bundle contains a redirected or unsupported entry": "bundle_entry",
    "LPAC bundle entry could not be safely staged": "bundle_stage",
    "LPAC bundle file exceeds its size limit": "bundle_size",
    "LPAC bundle file changed or exceeded its size limit": "bundle_change",
    "LPAC bundle file changed during staging": "bundle_change",
    "LPAC bundle file resolved outside its selected path": "bundle_integrity",
    "staged LPAC worker content differs from its selected source": "bundle_integrity",
    "LPAC bundle source changed during staging": "bundle_change",
    "LPAC bundle directory limit exceeded": "bundle_limit",
    "LPAC bundle directory entry limit exceeded": "bundle_limit",
    "LPAC bundle file count or total size limit exceeded": "bundle_limit",
    "Windows process attributes are unavailable": "process_attributes",
    "Windows process attributes could not be initialised": "process_attributes",
    "AppContainer policy is unavailable": "appcontainer_attribute",
    "LPAC opt-out policy is unavailable": "lpac_attribute",
    "Windows system root is unavailable": "system_root",
    "Windows LPAC worker could not be created": "process_create",
    "suspended worker token could not be opened": "token_open",
    "worker is not an AppContainer": "token_container",
    "worker AppContainer SID is unavailable": "token_sid",
    "worker AppContainer SID could not be read": "token_sid",
    "worker AppContainer SID differs from its owned profile": "token_sid",
    "worker token could not be checked": "token_check",
    "synthetic LPAC access descriptor could not be built": "lpac_check",
    "worker retained ALL APPLICATION PACKAGES access": "lpac_check",
    "owned LPAC Job Object could not be created": "job_create",
    "LPAC worker could not be placed in its one-process Job Object": "job_assign",
    "LPAC worker Job Object membership is unverified": "job_verify",
    "verified LPAC worker could not be resumed": "resume",
}
_SAFE_CLEANUP_FAILURES = {
    "owned Job Object did not close": "job_close",
    "worker termination was unverified": "worker_terminate",
    "worker exit was unverified": "worker_exit",
    "worker thread handle did not close": "thread_handle_close",
    "worker process handle did not close": "process_handle_close",
    "staged worker file could not be removed": "staged_file_remove",
    "staged worker directory could not be removed": "staged_directory_remove",
    "AppContainer SID could not be released": "sid_release",
    "disposable AppContainer profile could not be removed": "profile_remove",
}


def _safe_launch_reason(detail: str) -> str | None:
    if detail in _SAFE_LAUNCH_FAILURES:
        return _SAFE_LAUNCH_FAILURES[detail]
    parts = detail.split("; ")
    if parts and all(part in _SAFE_CLEANUP_FAILURES for part in parts):
        return "cleanup:" + ",".join(sorted({_SAFE_CLEANUP_FAILURES[part] for part in parts}))
    if re.fullmatch(r"worker LPAC access policy could not be checked \(Windows error \d+\)", detail):
        return "lpac_check"
    return None


def check_packaged_mitigations(bundle: Path) -> dict[str, bool]:
    if os.name != "nt":
        raise RuntimeError("packaged LPAC mitigation check requires Windows")
    try:
        bundle = bundle.resolve(strict=True)
        executable = bundle / "omnix-backend.exe"
        if not executable.is_file() or not (bundle / "_internal" / "python313.dll").is_file():
            raise RuntimeError("packaged onedir backend is unavailable")
        with LpacWorker(executable, ("--provider-worker",), stage_bundle=True,
                        capture_image_mitigations=True) as worker:
            result = worker.image_mitigations
            if not isinstance(result, dict) or not result or any(type(value) is not bool for value in result.values()):
                raise RuntimeError("suspended worker mitigation snapshot is unavailable")
            return result
    except LpacUnavailable as exc:
        detail = str(exc)
        # Only these fixed names and a numeric native error may leave the
        # diagnostic. Other native errors can contain private bundle paths.
        if re.fullmatch(
            r"suspended worker (?:dynamic_code|signature|image_load) mitigation policy "
            r"is unavailable \(Windows error \d+\)", detail,
        ):
            raise RuntimeError(f"packaged LPAC mitigation snapshot failed: {detail}") from None
        reason = _safe_launch_reason(detail)
        raise RuntimeError(f"packaged LPAC mitigation snapshot failed during {reason or 'unclassified_worker_launch'}") from None
    except Exception:
        # The diagnostic must not publish private profile/build paths from an
        # unexpected native or staging exception into hosted logs.
        raise RuntimeError("packaged LPAC mitigation snapshot failed") from None


if __name__ == "__main__":
    selected = os.environ.get("OMNIX_LPAC_ONEDIR")
    if not selected:
        raise SystemExit("OMNIX_LPAC_ONEDIR must name the built onedir backend")
    print("LPAC packaged worker image mitigations: " +
          json.dumps(check_packaged_mitigations(Path(selected)), sort_keys=True))
