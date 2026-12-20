import sqlite3

import pytest

from omnix.backup_session_differences import _sessions, review_backup_session_differences
from omnix.brain import MarkdownVault
from omnix.portable_backup import create_encrypted_export

PASSWORD = "synthetic archive passphrase"


def fixture(tmp_path, count=1):
    database = tmp_path / "current.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE sessions(id TEXT PRIMARY KEY, title TEXT NOT NULL)")
        connection.execute("CREATE TABLE messages(id TEXT, content TEXT)")
        connection.execute("INSERT INTO messages VALUES ('private-id', 'PRIVATE MESSAGE')")
        connection.executemany("INSERT INTO sessions VALUES (?, ?)",
                               [(f"private-id-{i:03}", f"Archived title {i}") for i in range(count)])
    vault = MarkdownVault(tmp_path / "brain")
    archive = tmp_path / "archive.omx"
    create_encrypted_export(database, vault.root, archive, PASSWORD)
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE sessions SET title = 'Current title'")
        connection.execute("INSERT INTO sessions VALUES ('new-private-id', 'New title')")
    return database, archive


def test_authenticated_title_review_is_read_only_and_excludes_ids_and_messages(tmp_path):
    database, archive = fixture(tmp_path)
    before = (database.read_bytes(), archive.read_bytes())
    result = review_backup_session_differences({"archive": str(archive), "passphrase": PASSWORD, "offset": 0}, database)
    assert result["counts"] == {"current_only": 1, "recovered_only": 0, "different": 1, "same": 0}
    assert result["writes_performed"] is False
    assert "Archived title 0" in str(result) and "New title" in str(result)
    # Titles may contain private text; record identifiers and messages are never returned.
    assert "PRIVATE MESSAGE" not in str(result) and "private-id" not in str(result)
    assert (database.read_bytes(), archive.read_bytes()) == before


def test_pagination_requires_both_unchanged_snapshots_and_fresh_authentication(tmp_path):
    database, archive = fixture(tmp_path, 55)
    body = {"archive": str(archive), "passphrase": PASSWORD, "offset": 0}
    first = review_backup_session_differences(body, database)
    assert len(first["changes"]) == 50 and first["next_offset"] == 50
    bound = {**body, "offset": 50, "archive_sha256": first["archive_sha256"], "current_sha256": first["current_sha256"]}
    last = review_backup_session_differences(bound, database)
    assert len(last["changes"]) == 6 and last["next_offset"] is None
    with pytest.raises(ValueError):
        review_backup_session_differences({**body, "offset": 50}, database)
    with pytest.raises(ValueError):
        review_backup_session_differences({**bound, "passphrase": "incorrect passphrase"}, database)
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE sessions SET title = 'Changed again' WHERE id = 'new-private-id'")
    with pytest.raises(ValueError, match="could not be verified"):
        review_backup_session_differences(bound, database)


def test_invalid_inputs_and_unsafe_titles_fail_closed(tmp_path):
    database, archive = fixture(tmp_path)
    body = {"archive": str(archive), "passphrase": PASSWORD, "offset": 0}
    for patch in ({"offset": True}, {"offset": 1}, {"archive": "relative.omx"}, {"extra": 1},
                  {"archive_sha256": "0" * 64}, {"passphrase": "short"}):
        with pytest.raises(ValueError):
            review_backup_session_differences({**body, **patch}, database)
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE sessions SET title = ? WHERE id = 'new-private-id'", ("unsafe\nlabel",))
    result = review_backup_session_differences(body, database)
    assert next(row for row in result["changes"] if row["state"] == "current_only")["current_title"] is None
    connection = sqlite3.connect(":memory:")
    try:
        connection.executescript("CREATE VIEW sessions AS SELECT 'x' AS id, 'title' AS title;")
        with pytest.raises(ValueError, match="Unrecognised"):
            _sessions(connection.serialize())
    finally:
        connection.close()
