"""Unit controls for the opt-in CI-only probe. No network or credential access."""
import os
import socket
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts import check_packaged_worker_boundaries as runner
from scripts import lpac_worker_boundary_probe as probe


@pytest.mark.parametrize("status, kind, expected", [
    (0, 0, "no_missing_capability"), (0, 1, "private_network"),
    (0, 2, "internet_client"), (0, 3, "internet_client_server"),
    (0, 99, "unavailable"), (5, 1, "unavailable"),
])
def test_network_diagnosis_is_fixed_loopback_and_never_infers_success(monkeypatch, status, kind, expected):
    from types import SimpleNamespace

    class Diagnose:
        def __call__(self, target, output):
            assert target == "127.0.0.1"
            output._obj.value = kind
            return status

    def library(name, **kwargs):
        assert name == "firewallapi.dll" and kwargs["winmode"] == 0x800
        return SimpleNamespace(NetworkIsolationDiagnoseConnectFailureAndGetInfo=Diagnose())

    monkeypatch.setattr(probe.ctypes, "WinDLL", library, raising=False)
    assert probe._diagnose_loopback_capability() == expected


def test_network_diagnosis_redacts_untrusted_and_duplicate_output():
    from scripts.check_packaged_worker_boundaries import network_diagnosis

    assert network_diagnosis(b"private path\nomnix_lpac_network_diagnosis:private_network\n") == "private_network"
    assert network_diagnosis(b"omnix_lpac_network_diagnosis:private path\n") == "unavailable"
    assert network_diagnosis(b"omnix_lpac_network_diagnosis:private_network\n" * 2) == "unavailable"
    assert network_diagnosis(b"x" * 4097) == "unavailable"


def test_native_observations_are_bounded_and_redacted():
    observations = []
    probe._observe(observations, "outside_file", "open", 3)
    probe._observe(observations, "child_process", "spawn", 5)
    probe._observe(observations, "private path", "open", 1)
    probe._observe(observations, "loopback", "private text", 1)
    assert observations == ["outside_file:open:3", "child_process:spawn:5"]
    from scripts.check_packaged_worker_boundaries import os_observations
    raw = b"\n".join(b"omnix_lpac_os_observation:" + item.encode() for item in observations)
    assert os_observations(raw) == tuple(observations)
    assert os_observations(raw + b"\nomnix_lpac_os_observation:outside_file:open:5") == ()
    assert os_observations(b"omnix_lpac_os_observation:loopback:connect:99999") == ()
    assert os_observations(b"omnix_lpac_os_observation:private:open:3") == ()
    assert os_observations(b"omnix_lpac_os_observation:outside_file:private text:3") == ()


def test_probe_requires_hosted_explicit_gate(monkeypatch, tmp_path):
    monkeypatch.delenv("OMNIX_LPAC_WORKER_BOUNDARY_DIAGNOSTIC", raising=False)
    with pytest.raises(runner.BoundaryDiagnosticError, match="stage=gate reason=unavailable"):
        runner.check_worker_boundaries(tmp_path)


@pytest.mark.parametrize("nonce", ["../outside", "a" * 31, "A" * 32, "a" * 33, None])
def test_fixture_identifier_cannot_select_paths(nonce):
    with pytest.raises(ValueError, match="identifier"):
        probe.fixture_paths(nonce)


def test_staged_fixture_uses_host_root_even_when_localappdata_is_redirected(monkeypatch, tmp_path):
    host = tmp_path / "host"
    stage = host / ("OMNIX-LPAC-Runtime-" + "a" * 32)
    monkeypatch.setattr(probe.sys, "executable", str(stage / "omnix-backend.exe"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "redirected"))
    inside, outside, protected = probe.fixture_paths("b" * 32)
    assert outside.parent == host
    assert inside.parent == protected.parent == stage / "_internal"
    monkeypatch.setattr(probe.sys, "executable", str(tmp_path / "bundle" / "omnix-backend.exe"))
    assert probe.fixture_paths("b" * 32)[1].parent == tmp_path / "redirected"


@pytest.mark.skipif(os.name != "nt", reason="Windows-only probe contracts")
def test_fixed_probe_reports_exact_denials_without_reading_real_credentials(monkeypatch, tmp_path):
    inside, outside, protected = (tmp_path / name for name in ("inside", "outside", "protected"))
    inside.write_bytes(probe.MARKER)
    protected.write_bytes(b"synthetic ciphertext")
    monkeypatch.setattr(probe, "fixture_paths", lambda nonce: (inside, outside, protected))
    original_read = probe._read_marker
    monkeypatch.setattr(probe, "_read_marker", lambda path, *args: "denied" if path == outside else original_read(path, *args))
    monkeypatch.setattr(probe, "_process_access", lambda pid: "denied")
    monkeypatch.setattr(probe, "dpapi_transform", lambda data, *, protect: None)
    network_denied = OSError("synthetic denial")
    network_denied.winerror = 10013
    monkeypatch.setattr(socket, "create_connection", Mock(side_effect=network_denied))
    child = Mock(return_value="denied")
    monkeypatch.setattr(probe, "_child_process_access", child)
    result = probe.probe({"nonce": "a" * 32, "port": 12345, "parent_pid": os.getppid()})
    assert result == runner._ISOLATED
    child.assert_called_once()


@pytest.mark.skipif(os.name != "nt", reason="Windows-only probe contracts")
def test_native_child_control_terminates_without_resuming():
    assert probe._child_process_access() == "allowed"


@pytest.mark.parametrize(("code", "expected"), [(5, "denied"), (1816, "unexpected"), (2, "unexpected")])
def test_native_child_failure_requires_explicit_access_denial(monkeypatch, code, expected):
    from types import SimpleNamespace

    class Function:
        def __init__(self, function):
            self.function = function

        def __call__(self, *args):
            return self.function(*args)

    def directory(buffer, size):
        buffer.value = "C:\\Windows\\System32"
        return len(buffer.value)

    def create(executable, command, _a, _b, inherit, flags, *_rest):
        assert Path(executable).name == "cmd.exe"
        assert not inherit and flags == 0x08000004
        return False

    kernel = SimpleNamespace(**{name: Function(fn) for name, fn in {
        "GetSystemDirectoryW": directory, "CreateProcessW": create,
        "TerminateProcess": lambda *_: True, "WaitForSingleObject": lambda *_: 0,
        "CloseHandle": lambda *_: True,
    }.items()})
    monkeypatch.setattr(probe.ctypes, "WinDLL", lambda *_a, **_kw: kernel, raising=False)
    monkeypatch.setattr(probe.ctypes, "get_last_error", lambda: code, raising=False)
    observations = []
    assert probe._child_process_access(observations) == expected
    assert observations == [f"child_process:spawn:{code}"]


@pytest.mark.parametrize(("flags", "limit", "expected"), [
    (0x2008, 1, True), (0x2008, 2, False), (0x2808, 1, False), (0x8, 1, False),
])
def test_job_quota_supplement_requires_exact_non_breakaway_policy(flags, limit, expected):
    from types import SimpleNamespace

    class Query:
        def __call__(self, job, info_class, output, size, returned):
            assert job is None and info_class == 9 and size > 0
            output._obj.BasicLimitInformation.LimitFlags = flags
            output._obj.BasicLimitInformation.ActiveProcessLimit = limit
            return True

    assert probe._one_process_job_verified(SimpleNamespace(QueryInformationJobObject=Query())) is expected
    assert not probe._one_process_job_verified(SimpleNamespace())


@pytest.mark.parametrize(("code", "expected"), [(10013, "denied"), (10107, "unavailable"), (10061, "unexpected")])
def test_loopback_requires_explicit_access_denial(monkeypatch, code, expected):
    error = OSError("synthetic")
    error.winerror = code
    connect = Mock(side_effect=error)
    monkeypatch.setattr(socket, "create_connection", connect)
    assert probe._loopback_access(12345) == expected
    connect.assert_called_once_with(("127.0.0.1", 12345), timeout=3)
    if expected != "denied":
        result = runner._ISOLATED | {"loopback": expected}
        assert runner.mismatch_fields(result, runner._ISOLATED) == ("loopback",)


def test_socket_import_failure_does_not_prove_denial(monkeypatch):
    import builtins
    original = builtins.__import__

    def load(name, *args, **kwargs):
        if name == "socket":
            raise ImportError("synthetic")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", load)
    assert probe._loopback_access(12345) == "unexpected"


@pytest.mark.skipif(os.name != "nt", reason="Windows-only probe contracts")
@pytest.mark.parametrize("changes", [{"port": 0}, {"port": True}, {"parent_pid": 0},
                                     {"command": "ignored"}, {"nonce": "../outside"}])
def test_invalid_requests_fail_before_any_os_probe(monkeypatch, changes):
    process = Mock(side_effect=AssertionError("unexpected process access"))
    monkeypatch.setattr(probe, "_process_access", process)
    request = {"nonce": "a" * 32, "port": 12345, "parent_pid": os.getppid()} | changes
    with pytest.raises(ValueError):
        probe.probe(request)
    process.assert_not_called()


def test_instrumented_build_runs_after_loader_traces_stop():
    workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/desktop.yml").read_text(encoding="utf-8")
    build = workflow.index("- name: Check synthetic boundaries in separately packaged instrumented workers")
    for stop in ("- name: Summarise bounded LPAC side-by-side loader trace",
                 "- name: Stop bounded LPAC Code Integrity ETW trace",
                 "- name: Stop bounded LPAC loader File I/O trace"):
        assert workflow.index(stop) < build
def test_boundary_observations_never_emit_untrusted_values():
    from scripts.check_packaged_worker_boundaries import boundary_observations

    assert boundary_observations({"outside_file": "denied", "loopback": "private path"},
                                 ("outside_file", "loopback", "private key")) == "outside_file=denied,loopback=unavailable"
    assert boundary_observations(None, ("outside_file",)) == "response_shape=unavailable"


def test_immutable_boundary_case_requires_the_product_token_and_job_checks(monkeypatch):
    from scripts import check_packaged_worker_boundaries as check
    from pathlib import Path

    calls = []

    def run(_exe, _argument, _request, *, immutable_runtime, token_evidence):
        calls.append(immutable_runtime)
        if token_evidence is not None:
            token_evidence.append(check.REQUIRED_TOKEN_BOUNDARIES)
        return 0, b"{}", b""

    monkeypatch.setattr(check, "_run_case", run)
    assert check.run_boundary_case(Path("fixture"), "fixture", b"{}", immutable_runtime=True)[0] == 0
    assert calls == [True]
    monkeypatch.setattr(check, "_run_case", lambda *args, **kwargs: (0, b"{}", b""))
    import pytest
    with pytest.raises(check.BoundaryDiagnosticError):
        check.run_boundary_case(Path("fixture"), "fixture", b"{}", immutable_runtime=True)


def test_native_marker_reader_uses_exact_synthetic_content(tmp_path):
    import os
    import pytest
    from scripts.lpac_worker_boundary_probe import MARKER, _read_marker

    if os.name != "nt":
        pytest.skip("Win32 file API")
    fixture = tmp_path / "synthetic.txt"
    assert _read_marker(fixture) == "unexpected"
    fixture.write_bytes(MARKER)
    assert _read_marker(fixture) == "allowed"
    fixture.write_bytes(MARKER + b"x")
    assert _read_marker(fixture) == "unexpected"
