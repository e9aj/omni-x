"""Exercise the packaged-probe payloads locally without claiming LPAC proof."""
import json
import os
from pathlib import Path
import subprocess
import sys

from scripts.check_packaged_lpac_protocol_boundaries import protocol_cases


def test_synthetic_protocol_cases_against_real_unisolated_workers():
    root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root / "src")
    env["PYTHONNOUSERSITE"] = "1"
    if os.name == "nt":
        from omnix.process_identity import current_windows_creation_time
        created = current_windows_creation_time()
    else:
        created = 0
    modules = {"--guardian-secret-worker": "omnix.guardian_isolated_worker",
               "--provider-worker": "omnix.provider_worker"}
    for label, argument, request, expected_code, expected in protocol_cases(os.getpid(), created):
        result = subprocess.run([sys.executable, "-m", modules[argument]], input=request,
                                capture_output=True, timeout=10, env=env, check=False)
        assert result.returncode == expected_code, label
        assert json.loads(result.stdout) == expected, label
        assert b"synthetic-" not in result.stdout + result.stderr, label
