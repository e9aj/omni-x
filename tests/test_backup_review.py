"""Recovery review uses synthetic files and never changes the current data."""
import os
import sys

import pytest

from omnix.backup_review import review_backup
from omnix.brain import MarkdownVault
from omnix.portable_backup import create_encrypted_export, stage_encrypted_export, recovery_rollback_manifest
from omnix.store import Store


@pytest.mark.skipif(os.name == "nt" and sys.version_info < (3, 13), reason="private mkdir ACL requires Windows Python 3.13")
def test_recovery_review_authenticates_both_archives_without_live_writes(tmp_path):
    database = tmp_path / "state.sqlite3"
    store = Store(database)
    store.db.close()
    vault = MarkdownVault(tmp_path / "Brain")
    vault.write("note.md", "synthetic original")
    archive, rollback, stage = (tmp_path / name for name in ("archive.omx", "rollback.omx", "stage"))
    password = "synthetic archive passphrase"
    create_encrypted_export(database, vault.root, archive, password)
    stage_encrypted_export(archive, stage, password)
    vault.write("note.md", "synthetic current")
    create_encrypted_export(database, vault.root, rollback, password)
    before = database.read_bytes(), (vault.root / "note.md").read_bytes()
    body = {"archive": str(archive), "stage": str(stage), "passphrase": password,
            "rollback": str(rollback), "rollback_passphrase": password}
    result = review_backup(body, database, vault.root)
    assert result["comparison"]["notes"]["different"] == 1
    assert result["rollback_receipt"]["stage_verified"] is True
    assert result["rollback_receipt"]["rollback_matches_current_snapshot"] is True
    assert result["writes_performed"] is False
    assert result["live_cutover_supported"] is False
    assert before == (database.read_bytes(), (vault.root / "note.md").read_bytes())
    with pytest.raises(ValueError, match="Recovery review failed") as error:
        review_backup({**body, "rollback_passphrase": "incorrect synthetic password"}, database, vault.root)
    assert password not in str(error.value)
    assert before == (database.read_bytes(), (vault.root / "note.md").read_bytes())
    vault.write("note.md", "synthetic later change")
    receipt = recovery_rollback_manifest(archive, stage, password, rollback, password,
                                         current_database=database, current_vault=vault.root)
    assert receipt["rollback_matches_current_snapshot"] is False
    vault.write("note.md", "synthetic current")
    import sqlite3
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE synthetic_change (value TEXT)")
    receipt = recovery_rollback_manifest(archive, stage, password, rollback, password,
                                         current_database=database, current_vault=vault.root)
    assert receipt["rollback_matches_current_snapshot"] is False


@pytest.mark.parametrize("path", ["relative.omx", "//server/share/archive.omx", r"\\server\share\archive.omx", "bad\x00path"])
def test_recovery_review_rejects_nonlocal_or_invalid_paths(tmp_path, path):
    with pytest.raises(ValueError, match="invalid recovery path"):
        review_backup({"archive": path, "stage": str(tmp_path), "passphrase": "synthetic passphrase"}, tmp_path, tmp_path)
