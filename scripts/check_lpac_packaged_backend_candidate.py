"""Check real packaged worker protocols in a disposable hosted LPAC candidate.

No model inference, credentials, external targets or production admission are used.
"""
from pathlib import Path
import subprocess

if __package__:
    from .check_packaged_lpac_guardian import check_guardian_worker
    from .check_packaged_lpac_worker import _check_packaged_case
else:
    from check_packaged_lpac_guardian import check_guardian_worker
    from check_packaged_lpac_worker import _check_packaged_case


def check_packaged_backend(candidate: Path) -> bool:
    """Run both checks even if one fails; log fixed result categories only."""
    results = []
    for label, check in (
        ("provider", lambda: _check_packaged_case(candidate, "parent-valid", immutable_runtime=True)),
        ("guardian", lambda: check_guardian_worker(candidate, immutable_runtime=True)),
    ):
        try:
            check()
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            results.append(False)
            print(f"Candidate packaged backend: kind={label} result=failed")
        else:
            results.append(True)
            print(f"Candidate packaged backend: kind={label} result=passed")
    return all(results)
