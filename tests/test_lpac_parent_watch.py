"""Synthetic parent-watch checks. No provider, credentials or network are used."""
import os
import subprocess
from pathlib import Path

import pytest

from omnix.python_process import python_command

from omnix.process_identity import duplicate_parent_watch_handle, verified_windows_parent_watch
from omnix.provider_worker import _watch_parent
from omnix.providers import ProviderError


@pytest.mark.parametrize("handle", [False, True, 0, -1, "12", 1 << 128])
def test_invalid_parent_watch_handles_fail_before_native_access(handle):
    with pytest.raises(OSError, match="identity is invalid"):
        verified_windows_parent_watch(handle, 10, 20)


def test_parent_watch_rejects_invalid_parent_and_non_windows_handle(monkeypatch):
    monkeypatch.setattr("omnix.worker_parent_watch.os.getppid", lambda: 10)
    with pytest.raises(ProviderError, match="parent is unavailable"):
        _watch_parent(True, 20, 30)
    if os.name != "nt":
        with pytest.raises(ProviderError, match="parent is unavailable"):
            _watch_parent(10, 20, 30)


@pytest.mark.skipif(os.name != "nt", reason="Windows handle duplication")
def test_windows_child_validates_duplicated_parent_identity():
    from omnix.process_identity import current_windows_creation_time

    # The child receives a handle value only after the parent duplicates it.
    # It checks a deliberately wrong creation time before accepting the real
    # identity, and closes the child-local handle after the positive control.
    code = """
import json, sys
from omnix.process_identity import verified_windows_parent_watch
value = json.loads(sys.stdin.readline())
handle, pid, created = value
try:
    verified_windows_parent_watch(handle, pid, created + 1)
except OSError:
    pass
else:
    raise SystemExit(2)
_, close = verified_windows_parent_watch(handle, pid, created)
if not close():
    raise SystemExit(3)
print('verified', flush=True)
"""
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    command, env = python_command(["-c", code], env)
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, env=env) as child:
        try:
            handle = duplicate_parent_watch_handle(int(child._handle))
            import json
            output, _ = child.communicate(json.dumps([handle, os.getpid(), current_windows_creation_time()]), timeout=10)
            assert child.returncode == 0 and output.strip() == "verified"
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
