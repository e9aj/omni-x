"""Controlled Windows regression for the production worker process limit."""

import os
import subprocess
import sys

import pytest

from omnix.process_isolation import OwnedProcessJob, ProcessIsolationError


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Objects only")
def test_owned_worker_cannot_create_a_second_process():
    source = (
        "import subprocess,sys\n"
        "sys.stdin.readline()\n"
        "try:\n"
        " subprocess.run([sys.executable,'-c','pass'],check=True,timeout=5)\n"
        " print('child-started')\n"
        "except OSError:\n"
        " print('child-denied')\n"
    )
    command = [sys.executable, "-c", source]

    # Show that this exact synthetic child normally starts on the runner.
    allowed = subprocess.run(command, input="go\n", capture_output=True, text=True,
                             timeout=10, check=True)
    assert allowed.stdout.strip() == "child-started"

    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True)
    with OwnedProcessJob(process, max_processes=1):
        output, error = process.communicate("go\n", timeout=10)
        assert process.returncode == 0, error
        assert output.strip() == "child-denied"


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Objects only")
def test_required_native_worker_handle_fails_closed():
    with pytest.raises(ProcessIsolationError, match="handle unavailable"):
        OwnedProcessJob(object(), max_processes=1, require_native_handle=True)
