"""The opaque handshake must not import provider or network authority."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

from omnix.worker_parent_watch import ParentWatchError, watch_parent


def test_handshake_import_does_not_load_provider_or_network_stack():
    source = Path(__file__).resolve().parents[1] / "src"
    code = """
import sys
sys.path.insert(0, sys.argv[1])
from omnix.lpac_provider_worker import broker_worker_main
for name in ('omnix.providers', 'omnix.provider_worker', 'omnix.secrets', 'socket', 'ssl', 'urllib.request'):
    if name in sys.modules:
        raise SystemExit(1)
"""
    result = subprocess.run([sys.executable, "-I", "-S", "-c", code, str(source)],
                            capture_output=True, timeout=10, check=False)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


@pytest.mark.parametrize("pid", [None, True, 0, -1, "1"])
def test_minimal_watchdog_rejects_invalid_identity(pid):
    with pytest.raises(ParentWatchError, match="parent is unavailable"):
        watch_parent(pid, None)


def test_minimal_watchdog_rejects_wrong_parent():
    with pytest.raises(ParentWatchError, match="parent is unavailable"):
        watch_parent(os.getppid() + 1, None)
