import pytest

from omnix.windows_lpac_token_probe import _RIGHTS, _verify_fixed_rights
from omnix.windows_lpac_worker import LpacWorker


def test_fixed_rights_require_host_positive_and_worker_denial():
    calls = []

    def allows(token, right):
        calls.append((token, right))
        return token == "host"

    assert _verify_fixed_rights(allows, "host", "worker") == (
        "file_read", "file_write", "process_create_thread", "process_vm_write")
    assert calls == [(token, right) for _, right in _RIGHTS for token in ("host", "worker")]
    assert [right for _, right in _RIGHTS] == [0x1, 0x2, 0x2, 0x20]
    for allows in (lambda *_: False, lambda *_: True):
        with pytest.raises(RuntimeError, match="unverified"):
            _verify_fixed_rights(allows, "host", "worker")


def test_capture_cannot_run_without_hosted_immutable_gate(tmp_path, monkeypatch):
    monkeypatch.delenv("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC", raising=False)
    image = tmp_path / "unused.exe"
    image.touch()
    with pytest.raises(ValueError, match="hosted immutable diagnostic"):
        LpacWorker("unused.exe", capture_token_boundaries=True)
    with pytest.raises(ValueError, match="hosted diagnostic gate"):
        LpacWorker(image, stage_bundle=True, immutable_runtime=True, capture_token_boundaries=True)
    with pytest.raises(ValueError, match="hosted immutable diagnostic"):
        LpacWorker("unused.exe", capture_token_boundaries=1)
