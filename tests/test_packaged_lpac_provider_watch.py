"""Exercise the packaged probe protocol with synthetic, non-network workers."""
import json
import os
from pathlib import Path
import subprocess

import pytest

from omnix.python_process import python_command

from omnix.process_identity import current_windows_creation_time, duplicate_parent_watch_handle
from omnix.providers import PROVIDERS
from scripts.check_packaged_lpac_worker import _CASES, _PROBE_PROVIDER, _probe_request


def test_probe_requests_are_bounded_and_never_select_a_real_provider():
    assert _PROBE_PROVIDER not in PROVIDERS
    for case in _CASES:
        request, expected = _probe_request(case, 123, 456, 789)
        assert expected["type"] == "error"
        if case == "legacy-invalid":
            assert request == {"parent_pid": 0}
            continue
        assert request["settings"] == {"provider": _PROBE_PROVIDER}
        assert request["credential"] is None
        assert request["messages"] == [] and request["stream"] is False
        assert request["parent_created"] == (790 if case == "parent-forged" else 789)
        assert request["parent_watch_handle"] == (0 if case == "handle-invalid" else 123)
        assert ("Unknown provider" in expected["error"]) == (case == "parent-valid")


@pytest.mark.parametrize("case,handle", [("unknown", 1), ("parent-valid", None),
                                         ("parent-valid", True), ("parent-valid", 0)])
def test_probe_rejects_invalid_construction(case, handle):
    with pytest.raises(ValueError):
        _probe_request(case, handle, 456, 789)


@pytest.mark.skipif(os.name != "nt", reason="Windows process handles")
@pytest.mark.parametrize("case", ["parent-valid", "parent-forged", "handle-invalid"])
def test_actual_provider_worker_checks_duplicated_parent_handle(case):
    # No real provider or credential is supplied. Each child is owned by this
    # test and is terminated on timeout, including when an assertion fails.
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    code = "from omnix.provider_worker import worker_main; raise SystemExit(worker_main())"
    command, env = python_command(["-c", code], env)
    with subprocess.Popen(command, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env) as child:
        try:
            handle = duplicate_parent_watch_handle(int(child._handle))
            request, expected = _probe_request(case, handle, os.getpid(), current_windows_creation_time())
            output, _ = child.communicate(json.dumps(request) + "\n", timeout=15)
            assert child.returncode == 1
            assert json.loads(output) == expected
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
