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
        raise RuntimeError("packaged LPAC mitigation snapshot failed during worker launch") from None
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
