import os
import subprocess
import sys
import time

import pytest

from omnix.worker_lock import WorkerLock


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
    process = subprocess.Popen([sys.executable, "-c", code, str(database), str(marker)],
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
