import hashlib
import os
import sqlite3

import pytest

from omnix.backup_rekey import preview_archive_rekey, rekey_encrypted_export
from omnix.backup_rekey_request import rekey_backup_request
from omnix.brain import MarkdownVault
from omnix.portable_backup import create_encrypted_export, verify_encrypted_export


OLD = "synthetic original passphrase"
NEW = "synthetic replacement passphrase"


def fixture(tmp_path):
    db = tmp_path / "live" / "state.sqlite3"
    db.parent.mkdir()
    connection = sqlite3.connect(db)
    connection.execute("CREATE TABLE sample (value TEXT)")
    connection.execute("INSERT INTO sample VALUES ('synthetic private value')")
    connection.commit()
    connection.close()
    vault = MarkdownVault(tmp_path / "brain")
    vault.create("fixture.md", "Synthetic private note")
    source = tmp_path / "original.omx"
    create_encrypted_export(db, vault.root, source, OLD)
    return db, vault.root, source


def test_rekey_creates_verified_copy_and_preserves_original(tmp_path):
    db, vault, source = fixture(tmp_path)
    original = source.read_bytes()
    preview = preview_archive_rekey(source, OLD)
    assert preview["archive_sha256"] == hashlib.sha256(original).hexdigest()
    target = tmp_path / "new.omx"
    result = rekey_encrypted_export(source, target, OLD, NEW, preview["archive_sha256"])
    assert result["export_verified"] and result["original_preserved"]
    assert result["new_archive_sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()
    assert source.read_bytes() == original and target.read_bytes() != original
    assert verify_encrypted_export(source, OLD) == verify_encrypted_export(target, NEW)
    with pytest.raises(ValueError, match="authentication"):
        verify_encrypted_export(target, OLD)
    with pytest.raises(ValueError, match="authentication"):
        verify_encrypted_export(source, NEW)
    assert b"Synthetic private note" not in target.read_bytes()
    assert db.exists() and (vault / "fixture.md").read_text() == "Synthetic private note"


def test_wrong_key_tampering_conflict_and_changed_source_fail_closed(tmp_path):
    _db, _vault, source = fixture(tmp_path)
    fingerprint = preview_archive_rekey(source, OLD)["archive_sha256"]
    target = tmp_path / "new.omx"
    with pytest.raises(ValueError, match="authentication"):
        rekey_encrypted_export(source, target, "wrong synthetic password", NEW, fingerprint)
    assert not target.exists()
    with pytest.raises(ValueError, match="different"):
        rekey_encrypted_export(source, target, OLD, OLD, fingerprint)
    target.write_bytes(b"existing data")
    with pytest.raises(FileExistsError):
        rekey_encrypted_export(source, target, OLD, NEW, fingerprint)
    assert target.read_bytes() == b"existing data"
    blob = source.read_bytes()
    source.write_bytes(blob[:-1] + bytes([blob[-1] ^ 1]))
    with pytest.raises(ValueError, match="changed"):
        rekey_encrypted_export(source, tmp_path / "other.omx", OLD, NEW, fingerprint)
    tampered_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="authentication"):
        rekey_encrypted_export(source, tmp_path / "other.omx", OLD, NEW, tampered_hash)
    assert not (tmp_path / "other.omx").exists()


def test_interrupted_write_does_not_publish_or_modify_source(tmp_path, monkeypatch):
    _db, _vault, source = fixture(tmp_path)
    original = source.read_bytes()
    fingerprint = preview_archive_rekey(source, OLD)["archive_sha256"]
    def fail_sync(_fd):
        raise OSError("synthetic interruption")
    monkeypatch.setattr(os, "fsync", fail_sync)
    with pytest.raises(OSError, match="interruption"):
        rekey_encrypted_export(source, tmp_path / "new.omx", OLD, NEW, fingerprint)
    assert source.read_bytes() == original
    assert not (tmp_path / "new.omx").exists()
    assert not list(tmp_path.glob(".omnix-rekey-*"))


def test_desktop_request_requires_confirmation_and_protects_live_data(tmp_path):
    db, vault, source = fixture(tmp_path)
    common = {"action": "preview", "archive": str(source), "old_passphrase": OLD}
    preview = rekey_backup_request(common, db, vault)
    create = {**common, "action": "create", "destination": str(tmp_path / "new.omx"),
              "new_passphrase": NEW, "archive_sha256": preview["archive_sha256"], "confirmed": True}
    with pytest.raises(ValueError):
        rekey_backup_request({**create, "confirmed": False}, db, vault)
    for target in (db.parent / "new.omx", vault / "new.omx", source):
        with pytest.raises(ValueError):
            rekey_backup_request({**create, "destination": str(target)}, db, vault)
    assert not (db.parent / "new.omx").exists()
    assert not (vault / "new.omx").exists()
    assert rekey_backup_request(create, db, vault)["export_verified"]


def test_redirected_destination_is_rejected(tmp_path):
    _db, _vault, source = fixture(tmp_path)
    link = tmp_path / "redirect"
    try:
        link.symlink_to(tmp_path / "brain", target_is_directory=True)
    except OSError:
        pytest.skip("symbolic links unavailable")
    fingerprint = preview_archive_rekey(source, OLD)["archive_sha256"]
    with pytest.raises((OSError, ValueError)):
        rekey_encrypted_export(source, link / "new.omx", OLD, NEW, fingerprint)
    assert not (tmp_path / "brain" / "new.omx").exists()

def test_failed_readback_preserves_both_original_and_published_copy(tmp_path, monkeypatch):
    import omnix.backup_rekey as rekey
    _db, _vault, source = fixture(tmp_path)
    original = source.read_bytes()
    fingerprint = preview_archive_rekey(source, OLD)["archive_sha256"]
    target = tmp_path / "new.omx"
    read = rekey._read_archive
    def interrupted_read(path):
        if path == target:
            raise OSError("synthetic readback interruption")
        return read(path)
    monkeypatch.setattr(rekey, "_read_archive", interrupted_read)
    with pytest.raises(OSError, match="interruption"):
        rekey_encrypted_export(source, target, OLD, NEW, fingerprint)
    assert source.read_bytes() == original
    assert verify_encrypted_export(source, OLD) == verify_encrypted_export(target, NEW)
