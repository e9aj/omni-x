import pytest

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
