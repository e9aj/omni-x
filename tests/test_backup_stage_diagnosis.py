import os
import sqlite3
import sys
from types import SimpleNamespace

import pytest

from omnix.backup_stage_diagnosis import diagnose_backup_stage
from omnix.brain import MarkdownVault
from omnix.portable_backup import create_encrypted_export, stage_encrypted_export

PASSWORD = "synthetic recovery passphrase"
requires_private_staging = pytest.mark.skipif(
    os.name == "nt" and sys.version_info < (3, 13),
    reason="Private Windows staging requires Python 3.13",
)


def fixture(tmp_path, count=3):
    live = tmp_path / "live"
    live.mkdir()
    database = live / "omnix.sqlite3"
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE sample (value TEXT)")
        db.execute("INSERT INTO sample VALUES ('synthetic private database')")
    vault = MarkdownVault(live / "Brain")
    for index in range(count):
        vault.create(f"notes/n{index:03}.md", f"synthetic private note {index}")
    archive = tmp_path / "archive.omx"
    stage = tmp_path / "stage"
    create_encrypted_export(database, vault.root, archive, PASSWORD)
    stage_encrypted_export(archive, stage, PASSWORD)
    body = {"archive": str(archive), "stage": str(stage), "passphrase": PASSWORD, "offset": 0}
    return database, vault.root, stage, body


@requires_private_staging
def test_diagnosis_reports_only_expected_entries_without_writing(tmp_path):
    database, vault, stage, body = fixture(tmp_path)
    (stage / "omnix.sqlite3").write_bytes(b"incomplete")
    (stage / "Brain/notes/n000.md").unlink()
    (stage / "Brain/notes/n001.md").write_text("different private content", encoding="utf-8")
    (stage / "unexpected.txt").write_text("private extra", encoding="utf-8")
    before = {str(p): p.read_bytes() for p in stage.rglob("*") if p.is_file()}
    result = diagnose_backup_stage(body, database, vault)
    assert result["database_state"] == "different"
    assert result["notes"] == {"match": 1, "missing": 1, "different": 1, "unavailable": 0}
    assert result["differences"] == [{"path": "notes/n000.md", "state": "missing"},
                                     {"path": "notes/n001.md", "state": "different"}]
    assert result["writes_performed"] is False and result["full_stage_verified"] is False
    assert "private" not in str(result) and "unexpected" not in str(result)
    assert before == {str(p): p.read_bytes() for p in stage.rglob("*") if p.is_file()}


@requires_private_staging
def test_pagination_rejects_changed_stage_and_wrong_password(tmp_path):
    database, vault, stage, body = fixture(tmp_path, 52)
    for path in (stage / "Brain/notes").glob("*.md"):
        path.unlink()
    first = diagnose_backup_stage(body, database, vault)
    assert len(first["differences"]) == 50 and first["next_offset"] == 50
    with pytest.raises(ValueError):
        diagnose_backup_stage({**body, "offset": 50}, database, vault)
    last = diagnose_backup_stage({**body, "offset": 50, "snapshot": first["snapshot"]}, database, vault)
    assert len(last["differences"]) == 2 and last["next_offset"] is None
    (stage / "Brain/notes/n000.md").write_text("new", encoding="utf-8")
    with pytest.raises(ValueError):
        diagnose_backup_stage({**body, "offset": 50, "snapshot": first["snapshot"]}, database, vault)
    with pytest.raises(ValueError):
        diagnose_backup_stage({**body, "passphrase": "wrong synthetic password"}, database, vault)


@requires_private_staging
def test_rejects_live_redirected_and_missing_directories_without_creating(tmp_path):
    database, vault, stage, body = fixture(tmp_path)
    for target in (database.parent, vault, tmp_path / "missing"):
        with pytest.raises(ValueError):
            diagnose_backup_stage({**body, "stage": str(target)}, database, vault)
    assert not (tmp_path / "missing").exists()
    link = stage / "Brain/notes/n000.md"
    link.unlink()
    try:
        link.symlink_to(database)
    except OSError:
        pytest.skip("Symbolic links unavailable")
    result = diagnose_backup_stage(body, database, vault)
    assert result["notes"]["unavailable"] == 1
    assert result["differences"] == [{"path": "notes/n000.md", "state": "unavailable"}]
    assert link.is_symlink()


@requires_private_staging
def test_rejects_hard_links_and_unbounded_requests(tmp_path):
    database, vault, stage, body = fixture(tmp_path)
    for extra in ({"offset": True}, {"offset": 51}, {"unexpected": True},
                  {"stage": str(stage / ".." / "stage")}):
        with pytest.raises(ValueError):
            diagnose_backup_stage({**body, **extra}, database, vault)
    note = stage / "Brain/notes/n000.md"
    try:
        os.link(note, tmp_path / "other.md")
    except OSError:
        pytest.skip("Hard links unavailable")
    result = diagnose_backup_stage(body, database, vault)
    assert result["notes"]["unavailable"] == 1


@requires_private_staging
def test_missing_note_directory_is_never_created(tmp_path):
    database, vault, stage, body = fixture(tmp_path)
    folder = stage / "Brain/notes"
    for note in folder.iterdir():
        note.unlink()
    folder.rmdir()
    result = diagnose_backup_stage(body, database, vault)
    assert result["notes"]["missing"] == 3
    assert not folder.exists()


@pytest.mark.parametrize("version", [(3, 11), (3, 12)])
def test_unsupported_windows_staging_rejected_before_archive_or_writes(tmp_path, monkeypatch, version):
    import omnix.portable_backup as backup

    def unexpected_verification(*args):
        pytest.fail("Unsupported Windows staging must reject before reading the archive")

    # Replace only the module's references, keeping pytest and pathlib on the
    # real host platform.
    monkeypatch.setattr(backup, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(backup, "sys", SimpleNamespace(version_info=version))
    monkeypatch.setattr(backup, "_verified_contents", unexpected_verification)
    destination = tmp_path / "stage"
    with pytest.raises(RuntimeError, match="private Windows staging requires Python 3.13 or newer"):
        backup.stage_encrypted_export(tmp_path / "archive.omx", destination, PASSWORD)
    assert not destination.exists()
