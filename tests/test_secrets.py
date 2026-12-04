from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import sys
import pytest

from omnix import secrets


def test_desktop_help_startup_does_not_require_cryptography():
    # The Windows DPAPI runtime must be importable without loading the AES-GCM
    # fallback dependency; this also protects the packaged startup probe.
    repository = Path(__file__).resolve().parents[1]
    code = r"""
import builtins, runpy, sys
original_import = builtins.__import__
def reject_cryptography(name, *args, **kwargs):
    if name == 'cryptography' or name.startswith('cryptography.'):
        raise ModuleNotFoundError(name)
    return original_import(name, *args, **kwargs)
builtins.__import__ = reject_cryptography
sys.argv = ['omnix-backend-entry', '--help']
try:
    runpy.run_path('src/omnix_backend_entry.py', run_name='__main__')
except SystemExit as result:
    if result.code != 0:
        raise
"""
    environment = os.environ.copy()
    source = str(repository / "src")
    environment["PYTHONPATH"] = source + os.pathsep + environment.get("PYTHONPATH", "")
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=repository, env=environment,
        capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 0, result.stderr or result.stdout


def test_fallback_secret_round_trip(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(secrets, "_is_windows", lambda: False)
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_MASTER_KEY", "test-only-master-key")
    monkeypatch.setattr(secrets, "_dpapi_protect", lambda value: None)
    monkeypatch.setattr(secrets, "_dpapi_unprotect", lambda value: None)
    secrets.set_secret("TEST_KEY", "secret-value")
    assert secrets.get_secret("TEST_KEY") == "secret-value"


def test_fallback_uses_aes_gcm_and_authenticates_ciphertext_and_secret_name(tmp_path: Path, monkeypatch):
    import base64
    import json

    monkeypatch.setattr(secrets, "_is_windows", lambda: False)
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_MASTER_KEY", "test-only-master-key")
    monkeypatch.setattr(secrets, "_dpapi_protect", lambda value: None)
    monkeypatch.setattr(secrets, "_dpapi_unprotect", lambda value: None)
    secrets.set_secret("TEST_KEY", "secret-value")
    path = tmp_path / "secrets.json"
    records = json.loads(path.read_text(encoding="utf-8"))
    assert records["TEST_KEY"]["kind"] == "aesgcm-v1"
    assert "secret-value" not in path.read_text(encoding="utf-8")

    original = base64.b64decode(records["TEST_KEY"]["value"])
    records["TEST_KEY"]["value"] = base64.b64encode(bytes([original[0] ^ 1]) + original[1:]).decode()
    path.write_text(json.dumps(records), encoding="utf-8")
    with pytest.raises(RuntimeError, match="integrity"):
        secrets.get_secret("TEST_KEY")

    secrets.set_secret("TEST_KEY", "secret-value")
    records = json.loads(path.read_text(encoding="utf-8"))
    records["OTHER_KEY"] = records.pop("TEST_KEY")
    path.write_text(json.dumps(records), encoding="utf-8")
    with pytest.raises(RuntimeError, match="integrity"):
        secrets.get_secret("OTHER_KEY")


def test_legacy_fallback_record_is_upgraded_atomically_on_read(tmp_path: Path, monkeypatch):
    import base64
    import hashlib
    import json

    monkeypatch.setattr(secrets, "_is_windows", lambda: False)
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_MASTER_KEY", "test-only-master-key")
    monkeypatch.setattr(secrets, "_dpapi_protect", lambda value: None)
    monkeypatch.setattr(secrets, "_dpapi_unprotect", lambda value: None)
    key = secrets._fallback_key()
    nonce = bytes(range(16))
    plaintext = b"legacy-synthetic-value"
    ciphertext = secrets._legacy_xor_stream(plaintext, key, nonce)
    record = {
        "kind": "fallback",
        "nonce": base64.b64encode(nonce).decode(),
        "value": base64.b64encode(ciphertext).decode(),
        "tag": base64.b64encode(hashlib.sha256(key + nonce + ciphertext).digest()).decode(),
    }
    path = tmp_path / "secrets.json"
    path.write_text(json.dumps({"LEGACY": record, "OTHER": record}), encoding="utf-8")

    assert secrets.get_secret("LEGACY") == plaintext.decode()
    upgraded = json.loads(path.read_text(encoding="utf-8"))
    assert upgraded["LEGACY"]["kind"] == "aesgcm-v1"
    assert upgraded["OTHER"]["kind"] == "fallback"
    assert secrets.get_secret("LEGACY") == plaintext.decode()


def test_delete_secret_preserves_other_records(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(secrets, "_is_windows", lambda: False)
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_MASTER_KEY", "test-only-master-key")
    monkeypatch.setattr(secrets, "_dpapi_protect", lambda value: None)
    secrets.set_secret("ONE", "first")
    secrets.set_secret("TWO", "second")
    assert secrets.delete_secret("ONE") is True
    assert secrets.delete_secret("ONE") is False
    assert secrets.get_secret("ONE") is None
    assert secrets.get_secret("TWO") == "second"


def test_record_presence_does_not_decrypt(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    (tmp_path / "secrets.json").write_text('{"TEST_KEY":{"kind":"dpapi","value":"invalid"}}', encoding="utf-8")
    monkeypatch.setattr(secrets, "get_secret", lambda _: pytest.fail("decrypted secret"))
    assert secrets.has_secret("TEST_KEY") is True
    assert secrets.has_secret("MISSING") is False


def test_concurrent_secret_updates_preserve_all_records(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(secrets, "_is_windows", lambda: False)
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_MASTER_KEY", "test-only-master-key")
    monkeypatch.setattr(secrets, "_dpapi_protect", lambda value: None)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda i: secrets.set_secret(f"KEY_{i}", f"value-{i}"), range(8)))
    assert [secrets.get_secret(f"KEY_{i}") for i in range(8)] == [f"value-{i}" for i in range(8)]


def test_concurrent_secret_updates_and_reads(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(secrets, "_is_windows", lambda: False)
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_MASTER_KEY", "test-only-master-key")
    monkeypatch.setattr(secrets, "_dpapi_protect", lambda value: None)
    secrets.set_secret("BASE", "initial")
    def operation(index):
        if index % 2:
            secrets.set_secret(f"KEY_{index}", "fixture")
        else:
            assert secrets.has_secret("BASE")
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(operation, range(24)))
    assert all(secrets.has_secret(f"KEY_{index}") for index in range(1, 24, 2))


def test_failed_atomic_replace_preserves_previous_records(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(secrets, "_is_windows", lambda: False)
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


def test_windows_dpapi_failure_does_not_fall_back_or_change_store(tmp_path: Path, monkeypatch):
    import pytest
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_MASTER_KEY", "synthetic-master")
    monkeypatch.setattr(secrets, "_is_windows", lambda: True)
    monkeypatch.setattr(secrets, "_dpapi_protect", lambda _value: None)
    with pytest.raises(RuntimeError, match="DPAPI could not protect"):
        secrets.set_secret("TEST_KEY", "synthetic-value")
    assert not (tmp_path / "secrets.json").exists()


@pytest.mark.skipif(os.name != "nt", reason="requires Windows DPAPI")
def test_windows_dpapi_round_trip_with_synthetic_credential(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    secrets.set_secret("TEST_KEY", "synthetic-credential")
    assert secrets.get_secret("TEST_KEY") == "synthetic-credential"
    assert "synthetic-credential" not in (tmp_path / "secrets.json").read_text(encoding="utf-8")
