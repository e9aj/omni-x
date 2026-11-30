from pathlib import Path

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
