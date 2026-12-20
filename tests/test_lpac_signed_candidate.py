import pytest
import hashlib
import json
from types import SimpleNamespace

from scripts.check_lpac_signed_candidate import _write_synthetic_attestation, check_signed_candidate
from omnix.worker_bundle_attestation import WorkerAttestationError, verify_worker_bundle


def test_synthetic_attestation_verifies_only_exact_bundle(tmp_path):
    bundle = tmp_path / "isolated-worker"
    internal = bundle / "_internal"
    internal.mkdir(parents=True)
    (bundle / "omnix-isolated-worker.exe").write_bytes(b"synthetic executable")
    (internal / "python313.dll").write_bytes(b"synthetic runtime")
    (internal / "base_library.zip").write_bytes(b"synthetic library")
    pin = _write_synthetic_attestation(bundle)
    attestation = tmp_path / "isolated-worker-attestation"
    assert len(verify_worker_bundle(bundle, attestation, pin)) == 3
    (internal / "python313.dll").write_bytes(b"changed runtime")
    with pytest.raises(WorkerAttestationError):
        verify_worker_bundle(bundle, attestation, pin)
    with pytest.raises(FileExistsError):
        _write_synthetic_attestation(bundle)


def test_signed_launcher_check_requires_hosted_experiment(monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_ACTIONS", "false")
    with pytest.raises(RuntimeError, match="hosted source experiment required"):
        check_signed_candidate(tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("credential_denied", [True, False])
def test_signed_launcher_requires_actual_token_credential_check(monkeypatch, tmp_path, credential_denied):
    import scripts.check_lpac_signed_candidate as candidate
    import omnix.process_identity as identity
    import omnix.windows_lpac_worker as worker
    from omnix import worker_bundle_attestation as attestation

    bundle = tmp_path.resolve() / "isolated-worker"
    bundle.mkdir()
    environment = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted",
                   "OMNIX_LPAC_CPYTHON_EXPERIMENT": "1", "OMNIX_LPAC_NO_DLL_MANIFEST": "1",
                   "RUNNER_TEMP": str(tmp_path.resolve())}
    monkeypatch.setattr(candidate, "os", SimpleNamespace(name="nt", environ=environment))
    monkeypatch.setattr(candidate, "_write_synthetic_attestation", lambda _: "a" * 64)
    monkeypatch.setattr(identity, "current_windows_creation_time", lambda: 123)
    checks = []

    def credential_check(handle):
        checks.append(handle)
        return credential_denied

    def run_case(executable, argument, payload, **kwargs):
        assert kwargs["product_runtime"] is True
        assert worker.PRODUCT_LPAC_RUNTIME_VERIFIED is True
        assert attestation.PRODUCT_WORKER_SIGNING_KEY_SHA256 == "a" * 64
        if not kwargs["token_check"](argument):
            raise ValueError("credential access observed")
        if callable(payload):
            forged = json.loads(payload(42))["parent_created"] != 123
            if forged:
                return 1, json.dumps({"type": "error", "error": "Provider broker handshake failed"}).encode(), b""
            response = {"type": "provider_request", "request_id": "a" * 43}
            return 0, json.dumps(response).encode(), b""
        if "path" in json.loads(payload):
            return 1, json.dumps({"error": "Guardian isolated review failed"}).encode(), b""
        if argument == "--provider-broker-worker":
            response = {"type": "provider_request", "request_id": "a" * 43}
        else:
            source = 'password = "synthetic-placeholder"\n'
            response = {"version": 1, "sha256": hashlib.sha256(source.encode()).hexdigest(),
                        "line_count": 1, "lines": [1]}
        return 0, json.dumps(response).encode(), b""

    monkeypatch.setattr(candidate, "_synthetic_dpapi_denial", credential_check)
    monkeypatch.setattr(candidate, "_run_case", run_case)
    assert candidate.check_signed_candidate(bundle) is credential_denied
    assert checks == ["--provider-broker-worker", "--provider-broker-worker",
                      "--guardian-secret-worker", "--guardian-secret-worker"]
    assert worker.PRODUCT_LPAC_RUNTIME_VERIFIED is False
    assert attestation.PRODUCT_WORKER_SIGNING_KEY_SHA256 is None


def test_signed_cases_bind_rejections_to_fixed_inputs():
    from scripts.check_lpac_signed_candidate import _signed_cases

    cases = {name: (argument, payload, watch, code, expected)
             for name, argument, payload, watch, code, expected in _signed_cases(123)}
    assert set(cases) == {"broker-valid", "broker-forged-parent", "guardian-valid", "guardian-extra-authority"}
    assert cases["broker-valid"][2:4] == (True, 0)
    assert cases["broker-forged-parent"][2:4] == (True, 1)
    extra = cases["guardian-extra-authority"]
    assert json.loads(extra[1])["path"] == "synthetic"
    assert extra[3] == 1

def test_signed_candidate_reports_only_fixed_preflight_categories(monkeypatch, tmp_path, capsys):
    import scripts.check_lpac_signed_candidate as candidate
    import omnix.process_identity as identity
    from omnix.windows_lpac_worker import ImmutableRuntimeError

    bundle = tmp_path.resolve() / "isolated-worker"
    bundle.mkdir()
    environment = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted",
                   "OMNIX_LPAC_CPYTHON_EXPERIMENT": "1", "OMNIX_LPAC_NO_DLL_MANIFEST": "1",
                   "RUNNER_TEMP": str(tmp_path.resolve())}
    monkeypatch.setattr(candidate, "os", SimpleNamespace(name="nt", environ=environment))
    monkeypatch.setattr(candidate, "_write_synthetic_attestation", lambda _: "a" * 64)
    monkeypatch.setattr(identity, "current_windows_creation_time", lambda: 123)

    def fail(*_args, **_kwargs):
        raise ImmutableRuntimeError("credential_boundary")

    monkeypatch.setattr(candidate, "_run_case", fail)
    assert candidate.check_signed_candidate(bundle) is False
    output = capsys.readouterr().out
    assert output.count("reason=preflight_credential_boundary") == 4
    assert str(bundle) not in output
