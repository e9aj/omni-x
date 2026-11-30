from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

from omnix import secrets


def test_fallback_secret_round_trip(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_MASTER_KEY", "test-only-master-key")
    monkeypatch.setattr(secrets, "_dpapi_protect", lambda value: None)
    monkeypatch.setattr(secrets, "_dpapi_unprotect", lambda value: None)
    secrets.set_secret("TEST_KEY", "secret-value")
    assert secrets.get_secret("TEST_KEY") == "secret-value"


def test_delete_secret_preserves_other_records(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_MASTER_KEY", "test-only-master-key")
    monkeypatch.setattr(secrets, "_dpapi_protect", lambda value: None)
    secrets.set_secret("ONE", "first")
    secrets.set_secret("TWO", "second")
    assert secrets.delete_secret("ONE") is True
    assert secrets.delete_secret("ONE") is False
    assert secrets.get_secret("ONE") is None
    assert secrets.get_secret("TWO") == "second"


def test_concurrent_secret_updates_preserve_all_records(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_MASTER_KEY", "test-only-master-key")
    monkeypatch.setattr(secrets, "_dpapi_protect", lambda value: None)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda i: secrets.set_secret(f"KEY_{i}", f"value-{i}"), range(8)))
    assert [secrets.get_secret(f"KEY_{i}") for i in range(8)] == [f"value-{i}" for i in range(8)]


def test_failed_atomic_replace_preserves_previous_records(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_MASTER_KEY", "test-only-master-key")
    monkeypatch.setattr(secrets, "_dpapi_protect", lambda value: None)
    secrets.set_secret("ONE", "first")
    def fail(*_args):
        raise OSError("synthetic failure")
    monkeypatch.setattr(secrets.os, "replace", fail)
    import pytest
    with pytest.raises(OSError, match="synthetic failure"):
        secrets.set_secret("TWO", "second")
    assert secrets.get_secret("ONE") == "first"
