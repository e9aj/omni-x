import hashlib

import pytest

from omnix.backup_note_recovery import inspect_recoverable_note, list_recoverable_notes, recover_note
from omnix.brain import MarkdownVault
from omnix.portable_backup import create_encrypted_export
from omnix.store import Store


@pytest.fixture
def archive_fixture(tmp_path):
    live = tmp_path / "live"
    live.mkdir()
    database = live / "omnix.sqlite3"
    store = Store(database)
    store.db.close()
    source = MarkdownVault(tmp_path / "source-brain")
    source.write("folder/sample.md", "Synthetic recovered note")
    archive = tmp_path / "archive.omx"
    password = "synthetic recovery password"
    create_encrypted_export(database, source.root, archive, password)
    return archive, password, source


def test_selective_recovery_authenticates_exact_note_and_never_overwrites(tmp_path, archive_fixture):
    archive, password, source = archive_fixture
    listing = list_recoverable_notes(str(archive), password)
    entry = listing["notes"][0]
    assert set(entry) == {"path", "sha256", "bytes"}
    assert "Synthetic recovered note" not in repr(listing)
    preview = inspect_recoverable_note(str(archive), password, entry["path"], entry["sha256"])
    assert preview["content"] == "Synthetic recovered note"
    assert hashlib.sha256(preview["content"].encode()).hexdigest() == entry["sha256"]
    target = MarkdownVault(tmp_path / "target-brain")
    target.write("existing.md", "Keep existing")
    with pytest.raises(ValueError):
        recover_note(target, str(archive), password, entry["path"], "0" * 64, "new.md")
    assert not (target.root / "new.md").exists()
    receipt = recover_note(target, str(archive), password, entry["path"], entry["sha256"], "new.md")
    assert receipt["path"] == "new.md"
    assert target.read("new.md") == preview["content"]
    with pytest.raises(ValueError):
        recover_note(target, str(archive), password, entry["path"], entry["sha256"], "existing.md")
    assert target.read("existing.md") == "Keep existing"
    assert source.read("folder/sample.md") == "Synthetic recovered note"


def test_bad_password_and_invalid_paths_fail_without_writes(tmp_path, archive_fixture):
    archive, password, _source = archive_fixture
    with pytest.raises(ValueError, match="authenticated"):
        list_recoverable_notes(str(archive), "wrong synthetic password")
    target = MarkdownVault(tmp_path / "target")
    digest = hashlib.sha256(b"Synthetic recovered note").hexdigest()
    for destination in ("../outside.md", "attachments/note.md", ".history/note.md", "bad.txt"):
        with pytest.raises(ValueError):
            recover_note(target, str(archive), password, "folder/sample.md", digest, destination)
    assert not (target.root / "new.md").exists()

def test_failed_authentication_never_opens_destination_vault(tmp_path, archive_fixture):
    archive, _password, _source = archive_fixture
    opened = []
    def factory():
        opened.append(True)
        return MarkdownVault(tmp_path / "must-not-exist")
    with pytest.raises(ValueError, match="authenticated"):
        recover_note(factory, str(archive), "incorrect synthetic password", "folder/sample.md", "0" * 64, "new.md")
    assert opened == []
    assert not (tmp_path / "must-not-exist").exists()
