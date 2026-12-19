import os
import sqlite3
import sys

import pytest

from omnix.brain import MarkdownVault
from omnix.portable_backup import (
    _core_record_comparison, compare_staged_recovery, create_encrypted_export, stage_encrypted_export,
)
from omnix.store import Store


@pytest.mark.skipif(os.name == "nt" and sys.version_info < (3, 13), reason="private Windows staging requires Python 3.13")
def test_recovery_comparison_detects_same_count_changed_records_without_disclosing_data(tmp_path):
    database = tmp_path / "current.sqlite3"
    store = Store(database)
    store.db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?)", ("session-private", "original private title", 1, 1))
    store.db.execute("INSERT INTO messages VALUES (?, ?, ?, ?, ?)", (1, "session-private", "user", "original private text", 1))
    store.db.commit()
    store.db.close()
    vault = MarkdownVault(tmp_path / "Brain")
    archive, stage = tmp_path / "archive.omx", tmp_path / "stage"
    password = "synthetic recovery passphrase"
    create_encrypted_export(database, vault.root, archive, password)
    stage_encrypted_export(archive, stage, password)
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE sessions SET title = ?", ("changed private title",))
        connection.execute("UPDATE messages SET content = ?", ("changed private text",))
    result = compare_staged_recovery(archive, stage, password, database, vault.root)
    assert result["database_counts"]["messages"] == {"current": 1, "recovered": 1}
    assert result["database_records"]["sessions"]["different"] == 1
    assert result["database_records"]["messages"]["different"] == 1
    assert result["database_records"]["jobs"]["same"] == 0
    assert "private" not in repr(result)


def test_comparison_limits_and_invalid_identity_are_reported_without_values(monkeypatch):
    def snapshot(identities):
        connection = sqlite3.connect(":memory:")
        try:
            connection.executescript("CREATE TABLE sessions(id, title); CREATE TABLE messages(id, session_id, role, content); CREATE TABLE jobs(id, state);")
            connection.executemany("INSERT INTO sessions VALUES (?, 'synthetic')", [(ident,) for ident in identities])
            connection.commit()
            return connection.serialize()
        finally:
            connection.close()
    duplicate = snapshot(["duplicate", "duplicate"])
    counts = [{"sessions": 2, "messages": 0, "jobs": 0}] * 2
    result = _core_record_comparison((duplicate, duplicate), counts)
    assert result["sessions"]["available"] is False
    monkeypatch.setattr("omnix.portable_backup.MAX_COMPARISON_ROWS", 1)
    limited = snapshot(["one", "two"])
    result = _core_record_comparison((limited, limited), counts)
    assert result["sessions"]["available"] is False
