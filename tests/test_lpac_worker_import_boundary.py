"""Exercise the narrow worker entry points without permitting network imports.

This source-level regression supplements, and cannot replace, packaged LPAC
boundary tests. No sockets, credentials or external services are used.
"""
import subprocess
import sys
from pathlib import Path

import pytest


_PROBE = r'''
import contextlib
import hashlib
import io
import json
import os
import sys

sys.path.insert(0, sys.argv[1])
blocked = ("socket", "_socket", "socketserver", "ssl", "_ssl", "http.client",
           "urllib.request", "requests", "httpx", "aiohttp", "urllib3",
           "omnix.desktop_server", "omnix.providers", "omnix.provider_worker", "omnix.runtime")
attempts = []
class ImportGuard:
    def find_spec(self, name, path=None, target=None):
        if any(name == item or name.startswith(item + ".") for item in blocked):
            attempts.append(name)
            raise ImportError("network or host authority import blocked")
        return None

sys.meta_path.insert(0, ImportGuard())
import omnix_isolated_entry
from omnix import process_identity

# Do not call native APIs with synthetic handles. On Windows the actual
# parent-watch import is reached and its native verification fails closed.
def reject_handle(*args):
    raise OSError("synthetic rejection")
process_identity.verified_windows_parent_watch = reject_handle

mode = sys.argv[2]
if mode == "guardian":
    source = 'password = "synthetic-placeholder"\n'
    request = {"version": 1, "kind": "python_secret_candidates", "source": source}
    expected = {"version": 1, "sha256": hashlib.sha256(source.encode()).hexdigest(),
                "line_count": 1, "lines": [1]}
    route = "--guardian-secret-worker"
    expected_code = 0
else:
    request = {"type": "broker_start", "request_id": "a" * 43, "parent_pid": os.getppid(),
               "parent_created": 1, "parent_watch_handle": 1}
    expected = {"type": "error", "error": "Provider broker handshake failed"}
    route = "--provider-broker-worker"
    expected_code = 1

sys.stdin = io.TextIOWrapper(io.BytesIO(json.dumps(request).encode() + b"\n"), encoding="utf-8")
output = io.StringIO()
with contextlib.redirect_stdout(output):
    code = omnix_isolated_entry.main([route])
assert code == expected_code and json.loads(output.getvalue()) == expected
assert not attempts, "forbidden import attempted"
assert not any(name == item or name.startswith(item + ".") for name in sys.modules for item in blocked)
'''


@pytest.mark.parametrize("mode", ["broker", "guardian"])
def test_narrow_worker_protocol_does_not_import_network_or_host_authority(mode):
    source = Path(__file__).resolve().parents[1] / "src"
    result = subprocess.run([sys.executable, "-I", "-S", "-c", _PROBE, str(source), mode],
                            capture_output=True, timeout=15, check=False)
    assert result.returncode == 0, "isolated worker import/protocol regression"
