import json
from types import SimpleNamespace

from scripts import check_lpac_experimental_core as experiment
from scripts import check_lpac_worker_matrix as matrix


def test_matrix_has_fixed_synthetic_cases_and_no_secret_payloads():
    cases = list(matrix.matrix_cases(123, 456))
    assert tuple(case[0] for case in cases) == matrix.CASES
    for label, argument, request, watch, code, expected in cases:
        payload = request(789) if callable(request) else request
        assert len(payload) <= 2048
        assert argument in ("--provider-worker", "--guardian-secret-worker", "--provider-broker-worker")
        assert code in (0, 1) and isinstance(expected, dict)
        assert watch == (not label.startswith("guardian-"))
        assert b"private" not in payload
        if label == "provider-parent-valid":
            assert json.loads(payload)["credential"] is None


def test_response_categories_are_fixed_and_do_not_expose_worker_output():
    assert matrix.classify_response(0, b'{"version":1}', b"", 0, {"version": 1}) == ("passed", "none", "none")
    assert matrix.classify_response(0, b'{"version":1,"version":1}', b"", 0, {"version": 1})[0] == "response_mismatch"
    result = matrix.classify_response(1, b"", b"failed to load Python DLL private-path", 0, {})
    assert result == ("boot_failed", "bootloader", "python_runtime_load")
    assert "private" not in repr(result)
    assert matrix.classify_response(0, b'{"version":1}', b"synthetic-secret", 0, {"version": 1})[0] != "passed"


def test_boot_failure_skips_only_the_same_worker_kind(monkeypatch, tmp_path):
    calls = []
    def run(_exe, argument, _request, **options):
        calls.append(argument)
        assert options["immutable_runtime"] is True
        return 1, b"", b"failed to load Python DLL private-path"
    results = matrix.run_matrix(tmp_path, run=run, created=456)
    assert calls == ["--provider-worker", "--guardian-secret-worker", "--provider-broker-worker"]
    assert [row[1] for row in results] == ["boot_failed", "not_run", "not_run", "boot_failed",
                                         "not_run", "not_run", "boot_failed", "not_run"]


def test_matrix_summary_requires_exact_fixed_rows_and_success_exit(monkeypatch, tmp_path):
    lines = [f"LPAC worker matrix: case={label} result=passed stage=none category=none" for label in matrix.CASES]
    output = ("untrusted private output\n" + "\n".join(lines)).encode()
    assert len(experiment.worker_matrix_summary(output)) == len(matrix.CASES)
    assert not experiment.worker_matrix_summary(output + b"\n" + lines[0].encode())
    assert not experiment.worker_matrix_summary(output.replace(b"category=none", b"category=private", 1))
    monkeypatch.setattr(experiment.subprocess, "run", lambda *_a, **_k: SimpleNamespace(stdout=output, returncode=1))
    assert not experiment.check_worker_matrix(tmp_path, {})
