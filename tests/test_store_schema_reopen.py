import json
import sqlite3
import uuid

import pytest

from omnix.store import Store, _apply_initial_schema
from omnix.usage_evidence import USAGE_EVIDENCE_INDEXES


def test_initial_schema_commits_all_ddl_together():
    db = sqlite3.connect(":memory:")
    try:
        _apply_initial_schema(db, "CREATE TABLE first (id INTEGER); CREATE TABLE second (id INTEGER);")
        assert not db.in_transaction
        assert {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")} == {"first", "second"}
    finally:
        db.close()


def test_initial_schema_rolls_back_partial_ddl_on_failure():
    db = sqlite3.connect(":memory:")
    try:
        db.execute("CREATE TABLE existing (id INTEGER)")
        db.execute("INSERT INTO existing VALUES (42)")
        db.commit()
        with pytest.raises(sqlite3.DatabaseError):
            _apply_initial_schema(db, "CREATE TABLE partial (id INTEGER); INVALID SQL;")
        assert not db.in_transaction
        assert db.execute("SELECT id FROM existing").fetchall() == [(42,)]
        assert db.execute("SELECT name FROM sqlite_master WHERE name='partial'").fetchone() is None
    finally:
        db.close()


def test_reopen_preserves_legacy_workforce_backfill(tmp_path):
    path = tmp_path / "synthetic.sqlite3"
    initial = Store(path)
    ident = str(uuid.uuid4())
    with initial.db:
        initial.db.execute("INSERT INTO workforce(id,name,definition_json,created) VALUES (?,?,?,?)",
                           (ident, "Synthetic", json.dumps({"tasks": []}), 1.0))
    initial.db.close()
    reopened = Store(path)
    try:
        assert reopened.db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert reopened.db.execute("SELECT count(*) FROM workforce_versions WHERE team_id=?", (ident,)).fetchone()[0] == 1
    finally:
        reopened.db.close()


def test_external_schema_change_reenters_migration_and_backs_up(tmp_path):
    path = tmp_path / "synthetic.sqlite3"
    initial = Store(path)
    initial.db.close()
    index = next(iter(USAGE_EVIDENCE_INDEXES))
    external = sqlite3.connect(path)
    try:
        external.execute(f'DROP INDEX "{index}"')
        external.commit()
    finally:
        external.close()
    reopened = Store(path)
    try:
        assert reopened.db.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name=?", (index,)).fetchone()
        assert len(list(tmp_path.glob("*.bak"))) == 1
    finally:
        reopened.db.close()


def test_reopen_uses_same_schema_only_after_successful_initialisation(tmp_path, monkeypatch):
    path = tmp_path / "synthetic.sqlite3"
    initial = Store(path)
    initial.db.close()
    statements = []
    connect = sqlite3.connect
    def traced_connect(*args, **kwargs):
        db = connect(*args, **kwargs)
        db.set_trace_callback(statements.append)
        return db
    monkeypatch.setattr(sqlite3, "connect", traced_connect)
    reopened = Store(path)
    reopened.db.close()
    assert any("sqlite_master" in sql for sql in statements)
    assert not any("CREATE TABLE" in sql.upper() for sql in statements)
