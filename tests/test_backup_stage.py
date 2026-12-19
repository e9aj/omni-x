from pathlib import Path
import os
import sys

import pytest

from omnix.backup_review import stage_backup
from omnix.brain import MarkdownVault
from omnix.portable_backup import create_encrypted_export, verify_staged_export
from omnix.store import Store


@pytest.fixture
def recovery_fixture(tmp_path):
    live = tmp_path / "live"
    live.mkdir()
    database = live / "omnix.sqlite3"
    store = Store(database)
    store.db.close()
    vault = MarkdownVault(tmp_path / "live-brain")
    vault.write("sample.md", "synthetic note")
    archive = tmp_path / "archive.omx"
    password = "synthetic recovery passphrase"
    create_encrypted_export(database, vault.root, archive, password)
    return database, vault.root, archive, password


@pytest.mark.skipif(os.name == "nt" and sys.version_info < (3, 13), reason="private Windows staging requires Python 3.13")
def test_stage_creates_verified_new_copy_and_preserves_live_data(tmp_path, recovery_fixture):
    database, vault, archive, password = recovery_fixture
    destination = tmp_path / "recovered"
    original = database.read_bytes(), (vault / "sample.md").read_bytes()
    body = {"archive": str(archive), "destination": str(destination), "passphrase": password, "confirmed": True}
    result = stage_backup(body, database, vault)
    assert result["stage_verified"] is True
    assert result["live_cutover_supported"] is False
    verify_staged_export(archive, destination, password)
    assert original == (database.read_bytes(), (vault / "sample.md").read_bytes())
    staged = (destination / "omnix.sqlite3").read_bytes()
    with pytest.raises(ValueError, match="Staging failed"):
        stage_backup(body, database, vault)
    assert (destination / "omnix.sqlite3").read_bytes() == staged


def test_stage_requires_confirmation_and_rejects_live_paths(tmp_path, recovery_fixture):
    database, vault, archive, password = recovery_fixture
    body = {"archive": str(archive), "destination": str(tmp_path / "new"), "passphrase": password, "confirmed": False}
    with pytest.raises(ValueError, match="confirmation"):
        stage_backup(body, database, vault)
    for destination in (database.parent / "nested", vault / "nested", tmp_path):
        with pytest.raises(ValueError, match="Staging failed"):
            stage_backup({**body, "confirmed": True, "destination": str(destination)}, database, vault)
    assert not (tmp_path / "new").exists()
    assert not (database.parent / "nested").exists()
    assert not (vault / "nested").exists()


@pytest.mark.skipif(os.name == "nt" and sys.version_info < (3, 13), reason="private Windows staging requires Python 3.13")
def test_bad_passphrase_never_creates_destination(tmp_path, recovery_fixture):
    database, vault, archive, _password = recovery_fixture
    destination = tmp_path / "new"
    with pytest.raises(ValueError, match="Staging failed"):
        stage_backup({"archive": str(archive), "destination": str(destination),
                      "passphrase": "incorrect recovery passphrase", "confirmed": True}, database, vault)
    assert not destination.exists()


def test_unverified_stage_is_preserved_for_inspection(tmp_path, recovery_fixture, monkeypatch):
    database, vault, archive, password = recovery_fixture
    destination = tmp_path / "new"
    def create_incomplete(_archive, target, _password):
        target.mkdir()
        (target / "marker").write_text("synthetic")
    def fail_verification(*_args):
        raise ValueError("synthetic failure")
    monkeypatch.setattr("omnix.backup_review.stage_encrypted_export", create_incomplete)
    monkeypatch.setattr("omnix.backup_review.verify_staged_export", fail_verification)
    with pytest.raises(ValueError, match="inspect"):
        stage_backup({"archive": str(archive), "destination": str(destination),
                      "passphrase": password, "confirmed": True}, database, vault)
    assert (destination / "marker").read_text() == "synthetic"


@pytest.mark.skipif(os.name == "nt" and sys.version_info < (3, 13), reason="private Windows staging requires Python 3.13")
def test_export_creates_verified_new_file_and_never_overwrites(tmp_path, recovery_fixture):
    from omnix.backup_review import export_backup
    from omnix.portable_backup import verify_encrypted_export
    database, vault, _archive, password = recovery_fixture
    destination = tmp_path / "new-export.omx"
    body = {"destination": str(destination), "passphrase": password, "confirmed": True}
    before = database.read_bytes(), (vault / "sample.md").read_bytes()
    result = export_backup(body, database, vault)
    assert result["export_verified"] is True
    assert verify_encrypted_export(destination, password)["notes"] == 1
    encrypted = destination.read_bytes()
    with pytest.raises(ValueError, match="Export failed"):
        export_backup(body, database, vault)
    assert destination.read_bytes() == encrypted
    assert before == (database.read_bytes(), (vault / "sample.md").read_bytes())


def test_export_rejects_unconfirmed_and_live_destinations(tmp_path, recovery_fixture):
    from omnix.backup_review import export_backup
    database, vault, _archive, password = recovery_fixture
    body = {"destination": str(tmp_path / "new.omx"), "passphrase": password, "confirmed": False}
    with pytest.raises(ValueError, match="confirmation"):
        export_backup(body, database, vault)
    for destination in (database.parent / "new.omx", vault / "new.omx"):
        with pytest.raises(ValueError, match="Export failed"):
            export_backup({**body, "confirmed": True, "destination": str(destination)}, database, vault)
        assert not destination.exists()
    assert not (tmp_path / "new.omx").exists()
