import os
import subprocess
import time

import pytest

from omnix.worker_lock import WorkerLock
from omnix.python_process import python_command


@pytest.mark.skipif(os.environ.get("OMNIX_RUN_PROVIDER_PROCESS_TESTS") != "1", reason="real process test runs in hosted CI")
def test_worker_lock_excludes_other_process_and_releases_on_exit(tmp_path):
    database = tmp_path / "queue.sqlite3"
    marker = tmp_path / "ready"
    code = (
        "import pathlib,sys; from omnix.worker_lock import WorkerLock; "
        "lock=WorkerLock(pathlib.Path(sys.argv[1])); "
        "assert lock.acquire(); pathlib.Path(sys.argv[2]).write_text('ready'); "
        "sys.stdin.read(1)"
    )
    command, environment = python_command(["-c", code, str(database), str(marker)])
    process = subprocess.Popen(command, env=environment,
                               stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    contender = WorkerLock(database)
    try:
        deadline = time.monotonic() + 15
        while not marker.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert marker.exists(), "lock holder did not start"
        assert not contender.acquire()
        process.kill()
        process.wait(timeout=5)
        assert contender.acquire()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        if process.stdin:
            process.stdin.close()
        if process.stderr:
            process.stderr.close()
        contender.close()
