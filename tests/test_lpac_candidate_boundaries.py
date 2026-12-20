import hashlib
import json
from types import SimpleNamespace

import pytest

from scripts import check_lpac_candidate_boundaries as candidate
from scripts import check_packaged_worker_boundaries as boundaries


def test_bundle_identity_accepts_only_explicit_runtime_replacements(tmp_path):
    original, copied = tmp_path / "original", tmp_path / "copy"
    for root in (original, copied):
        (root / "_internal").mkdir(parents=True)
        (root / "worker.exe").write_bytes(b"unchanged")
        (root / "_internal" / "python313.dll").write_bytes(b"original")
    built = tmp_path / "built.dll"
    built.write_bytes(b"candidate")
    (copied / "_internal" / "python313.dll").write_bytes(b"candidate")
    images = (("python313.dll", built),)
    candidate.verify_copy_identity(original, copied, images)
    (copied / "worker.exe").write_bytes(b"modified")
    with pytest.raises(ValueError, match="identity"):
        candidate.verify_copy_identity(original, copied, images)
    assert (original / "_internal" / "python313.dll").read_bytes() == b"original"


def test_rejection_cases_are_fixed_and_do_not_contain_real_credentials():
    cases = candidate.rejection_cases()
    assert len(cases) == 5
    for label, argument, request, expected in cases:
        assert argument in {"--provider-broker-worker", "--guardian-secret-worker"}
        assert request.endswith(b"\n") and len(request) <= 512
        output = json.dumps(expected).encode()
        assert candidate._matches_rejection(1, output, b"", expected)
        assert not candidate._matches_rejection(0, output, b"", expected)
        assert not candidate._matches_rejection(1, output, b"synthetic", expected)
        assert not candidate._matches_rejection(1, output + b" " * 4096, b"", expected)
        assert not candidate._matches_rejection(1, b'{"error":1,"error":2}', b"", expected)


def test_host_and_lpac_rejections_both_required(tmp_path, monkeypatch):
    calls = []
    cases = candidate.rejection_cases()
    expected = {request: result for _, _, request, result in cases}

    def response(request):
        return json.dumps(expected[request]).encode()

    def host(_command, *, input, **_kwargs):
        calls.append("host")
        return SimpleNamespace(returncode=1, stdout=response(input), stderr=b"")

    def lpac(_exe, _argument, request, **kwargs):
        assert kwargs["immutable_runtime"] is True
        calls.append("lpac")
        return 1, response(request), b""

    monkeypatch.setattr(candidate.subprocess, "run", host)
    monkeypatch.setattr(candidate, "_host_environment", lambda: {"SystemRoot": "synthetic", "LOCALAPPDATA": "synthetic"})
    monkeypatch.setattr(candidate, "_run_case", lpac)
    candidate.check_candidate_rejections(tmp_path)
    assert calls == ["host", "lpac"] * len(cases)
    monkeypatch.setattr(candidate, "_run_case", lambda *_a, **_kw: (0, b"{}", b""))
    with pytest.raises(ValueError, match="LPAC rejection"):
        candidate.check_candidate_rejections(tmp_path)


def test_synthetic_opt_ins_restored_on_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_LPAC_WORKER_BOUNDARY_DIAGNOSTIC", "previous")
    monkeypatch.delenv("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC", raising=False)

    def failed(_bundle, *, immutable_runtime):
        assert immutable_runtime
        assert candidate.os.environ["OMNIX_LPAC_WORKER_BOUNDARY_DIAGNOSTIC"] == "1"
        assert candidate.os.environ["OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"] == "1"
        raise RuntimeError("fixed failure")

    monkeypatch.setattr(candidate, "check_worker_boundaries", failed)
    with pytest.raises(RuntimeError):
        candidate.check_instrumented_candidate(tmp_path)
    assert candidate.os.environ["OMNIX_LPAC_WORKER_BOUNDARY_DIAGNOSTIC"] == "previous"
    assert "OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC" not in candidate.os.environ


@pytest.mark.parametrize(("error", "reason"), [
    (OSError("private path"), "os_error"),
    (TimeoutError("private path"), "timeout"),
    (ValueError("private response"), "invalid_response"),
    (RuntimeError("private response"), "failed"),
])
def test_boundary_failure_reports_only_fixed_categories(error, reason, capsys):
    candidate.report_boundary_failure("instrumented", error)
    assert capsys.readouterr().out == (
        f"Experimental no-DLL-manifest isolated controls: unavailable stage=instrumented reason={reason}\n")
    with pytest.raises(ValueError):
        boundaries.BoundaryDiagnosticError("private path", reason)


def test_boundary_failure_preserves_precise_fixed_stage(capsys):
    failure = boundaries.BoundaryDiagnosticError("dpapi", "control_mismatch")
    candidate.report_boundary_failure("instrumented", failure)
    assert capsys.readouterr().out.endswith("stage=dpapi reason=control_mismatch\n")


def test_boundary_mismatch_reports_only_fixed_names():
    assert boundaries.mismatch_fields(boundaries._ISOLATED.copy(), boundaries._ISOLATED) == ()
    changed = boundaries._ISOLATED | {"outside_file": "private value", "loopback": "private value"}
    assert boundaries.mismatch_fields(changed, boundaries._ISOLATED) == ("outside_file", "loopback")
    assert boundaries.mismatch_fields(changed | {"private key": "private value"}, boundaries._ISOLATED) == ("response_shape",)
    assert boundaries.mismatch_fields(["private value"], boundaries._ALLOWED) == ("response_shape",)
    with pytest.raises(ValueError):
        boundaries.mismatch_fields(changed, {"private key": "private value"})


def test_dpapi_failure_stops_before_fixture_creation(monkeypatch, tmp_path):
    (tmp_path / "omnix-backend.exe").write_bytes(b"synthetic")
    (tmp_path / "_internal").mkdir()
    monkeypatch.setattr(boundaries, "os", SimpleNamespace(name="nt", environ={
        "GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted",
        "OMNIX_LPAC_WORKER_BOUNDARY_DIAGNOSTIC": "1", "LOCALAPPDATA": str(tmp_path)}))
    monkeypatch.setattr(boundaries, "dpapi_transform", lambda *_a, **_kw: None)
    with pytest.raises(boundaries.BoundaryDiagnosticError, match="stage=dpapi reason=control_mismatch"):
        boundaries.check_worker_boundaries(tmp_path, immutable_runtime=True)
    assert list((tmp_path / "_internal").iterdir()) == []
