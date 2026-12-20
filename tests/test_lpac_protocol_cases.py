"""Exercise the packaged-probe payloads locally without claiming LPAC proof."""
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from omnix.python_process import python_command

from scripts.check_packaged_lpac_protocol_boundaries import protocol_cases


def test_packaged_response_parser_accepts_fields_and_rejects_duplicates():
    from scripts.check_packaged_lpac_protocol_boundaries import _unique_response_fields
    assert json.loads('{"type":"ok","nested":{"value":1}}', object_pairs_hook=_unique_response_fields) == {
        "type": "ok", "nested": {"value": 1}}
    with pytest.raises(ValueError, match="duplicate"):
        json.loads('{"type":"ok","type":"other"}', object_pairs_hook=_unique_response_fields)


@pytest.mark.parametrize("immutable_runtime", [False, True])
def test_owned_probe_pipe_writes_all_bytes_and_passes_parent_watch(monkeypatch, immutable_runtime):
    from scripts import check_packaged_lpac_protocol_boundaries as protocol
    fds = iter(range(10, 16))
    written, options = [], []
    class Worker:
        parent_watch_handle = 99
        def __init__(self, *_args, **kwargs):
            options.append(kwargs)
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            pass
        def wait(self, _timeout):
            return 0
    def write(_fd, data):
        written.append(bytes(data[:2]))
        return min(2, len(data))
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(get_osfhandle=lambda fd: fd))
    monkeypatch.setattr(protocol, "LpacWorker", Worker)
    monkeypatch.setattr(protocol.os, "pipe", lambda: (next(fds), next(fds)))
    monkeypatch.setattr(protocol.os, "set_inheritable", lambda *_: None)
    monkeypatch.setattr(protocol.os, "close", lambda *_: None)
    monkeypatch.setattr(protocol.os, "write", write)
    monkeypatch.setattr(protocol.os, "read", lambda *_: b"")
    result = protocol._run_case(Path("fixture.exe"), "--provider-broker-worker",
                                lambda handle: str(handle).encode() + b"-request\n", parent_watch=True,
                                immutable_runtime=immutable_runtime, diagnostic_attach=write)
    assert result == (0, b"", b"")
    assert b"".join(written) == b"99-request\n"
    assert options[0]["parent_watch"] is True
    assert options[0]["immutable_runtime"] is immutable_runtime
    assert options[0]["diagnostic_attach"] is write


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
        command, worker_env = python_command(["-m", modules[argument]], env)
        result = subprocess.run(command, input=request,
                                capture_output=True, timeout=10, env=worker_env, check=False)
        assert result.returncode == expected_code, label
        assert json.loads(result.stdout) == expected, label
        assert b"synthetic-" not in result.stdout + result.stderr, label
