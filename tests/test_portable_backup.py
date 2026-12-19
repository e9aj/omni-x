"""Synthetic fixtures only: the export path must not touch owner data."""
import base64
import json
import sqlite3
import os
import stat
import sys

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from omnix.brain import MarkdownVault
from omnix.portable_backup import (
    compare_staged_recovery,
    plan_offline_recovery,
    recovery_rollback_manifest,
    MAGIC,
    _key,
    _read_archive,
    create_encrypted_export,
    stage_encrypted_export,
    preview_staged_recovery,
    verify_encrypted_export,
    verify_staged_export,
)
from omnix.store import Store


def test_archive_reads_are_bounded_and_reject_redirected_files(tmp_path, monkeypatch):
    archive = tmp_path / "fixture.omx"
    data = b"x" * (len(MAGIC) + 144)
    archive.write_bytes(data)
    assert _read_archive(archive) == data
    monkeypatch.setattr("omnix.portable_backup.MAX_TOTAL", 1)
    with pytest.raises(ValueError, match="size"):
        _read_archive(archive)
    monkeypatch.undo()
    linked = tmp_path / "linked.omx"
    try:
        os.link(archive, linked)
    except OSError:
        pytest.skip("hard links are unavailable on this filesystem")
    with pytest.raises((ValueError, OSError)):
        _read_archive(linked)


def test_archive_rejects_symbolic_links_and_parent_traversal(tmp_path):
    archive = tmp_path / "fixture.omx"
    archive.write_bytes(b"x" * (len(MAGIC) + 44))
    with pytest.raises(ValueError, match="redirected"):
        _read_archive(tmp_path / "child" / ".." / archive.name)
    linked = tmp_path / "link.omx"
    try:
        linked.symlink_to(archive)
    except OSError:
        pytest.skip("symbolic links are unavailable on this filesystem")
    with pytest.raises((ValueError, OSError)):
        _read_archive(linked)


def _fixture(tmp_path):
    database = tmp_path / "state.sqlite3"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE example (value TEXT NOT NULL)")
    connection.execute("INSERT INTO example VALUES (?)", ("synthetic conversation",))
    connection.commit()
    connection.close()
    vault = MarkdownVault(tmp_path / "Brain")
    vault.write("projects/sample.md", "# Synthetic Brain note")
    (vault.attachments / "excluded.bin").write_bytes(b"synthetic attachment")
    (tmp_path / "secrets.json").write_text("synthetic credential store", encoding="utf-8")
    return database, vault.root


def _decode(path, password):
    blob = path.read_bytes()
    header = blob[:len(MAGIC) + 28]
    salt, nonce = header[len(MAGIC):len(MAGIC)+16], header[len(MAGIC)+16:]
    return json.loads(AESGCM(_key(password, salt)).decrypt(nonce, blob[len(header):], header))


def test_synthetic_export_is_encrypted_complete_for_stated_scope_and_read_only(tmp_path):
    database, vault = _fixture(tmp_path)
    before = sorted((path.relative_to(vault).as_posix(), path.stat().st_mtime_ns)
                    for path in vault.rglob("*") if path.is_file())
    output = tmp_path / "portable.omx"
    result = create_encrypted_export(database, vault, output, "long synthetic passphrase")
    assert result["notes"] == 1
    assert verify_encrypted_export(output, "long synthetic passphrase") == result
    assert sorted((path.relative_to(vault).as_posix(), path.stat().st_mtime_ns)
                  for path in vault.rglob("*") if path.is_file()) == before
    encrypted = output.read_bytes()
    for plaintext in (b"Synthetic Brain note", b"synthetic conversation", b"synthetic credential store"):
        assert plaintext not in encrypted
    payload = _decode(output, "long synthetic passphrase")
    assert payload["scope"] == ["sqlite", "brain_markdown_notes"]
    assert payload["excluded"] == ["credential_store", "brain_attachments", "brain_history", "webview_profiles"]
    assert payload["notes"][0]["path"] == "projects/sample.md"
    assert b"synthetic attachment" not in base64.b64decode(payload["database_b64"])
    assert b"synthetic credential store" not in base64.b64decode(payload["database_b64"])
    with pytest.raises(FileExistsError):
        create_encrypted_export(database, vault, output, "long synthetic passphrase")
    assert output.read_bytes() == encrypted


def test_export_rejects_wrong_passphrase_and_authenticated_tampering(tmp_path):
    database, vault = _fixture(tmp_path)
    output = tmp_path / "portable.omx"
    create_encrypted_export(database, vault, output, "long synthetic passphrase")
    with pytest.raises(ValueError, match="authentication"):
        verify_encrypted_export(output, "another long passphrase")
    blob = bytearray(output.read_bytes())
    blob[-1] ^= 1
    output.write_bytes(blob)
    with pytest.raises(ValueError, match="authentication"):
        verify_encrypted_export(output, "long synthetic passphrase")


def test_export_rejects_redirected_note_and_leaves_no_output(tmp_path):
    database, vault = _fixture(tmp_path)
    outside = tmp_path / "outside.md"
    outside.write_text("synthetic out-of-scope text", encoding="utf-8")
    try:
        (vault / "redirect.md").symlink_to(outside)
    except OSError:
        pytest.skip("file symlinks unavailable")
    output = tmp_path / "portable.omx"
    with pytest.raises(ValueError, match="redirected Brain file"):
        create_encrypted_export(database, vault, output, "long synthetic passphrase")
    assert not output.exists()


def test_export_rejects_redirected_vault_root(tmp_path):
    database, vault = _fixture(tmp_path)
    redirected = tmp_path / "redirected-brain"
    try:
        redirected.symlink_to(vault, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks unavailable")
    with pytest.raises(ValueError, match="redirected Brain root"):
        create_encrypted_export(database, redirected, tmp_path / "portable.omx", "long synthetic passphrase")


def test_export_rejects_oversized_note_and_invalid_passphrase_before_read(tmp_path, monkeypatch):
    database, vault = _fixture(tmp_path)
    output = tmp_path / "portable.omx"
    with pytest.raises(ValueError, match="passphrase"):
        create_encrypted_export(database, vault, output, "short")
    import omnix.portable_backup as portable_backup
    monkeypatch.setattr(portable_backup, "MAX_NOTE", 8)
    with pytest.raises(ValueError, match="exceeds export limit"):
        create_encrypted_export(database, vault, output, "long synthetic passphrase")
    assert not output.exists()


def test_verify_rejects_authenticated_unsafe_note_path(tmp_path):
    database, vault = _fixture(tmp_path)
    output = tmp_path / "portable.omx"
    password = "long synthetic passphrase"
    create_encrypted_export(database, vault, output, password)
    payload = _decode(output, password)
    payload["notes"][0]["path"] = "../outside.md"
    original = output.read_bytes()
    header = original[:len(MAGIC) + 28]
    salt, nonce = header[len(MAGIC):len(MAGIC)+16], header[len(MAGIC)+16:]
    output.write_bytes(header + AESGCM(_key(password, salt)).encrypt(
        nonce, json.dumps(payload).encode("utf-8"), header))
    with pytest.raises(ValueError, match="note path"):
        verify_encrypted_export(output, password)


@pytest.mark.parametrize("path", ["NUL.md", "folder /note.md", "part\\note.md", "part/COM1.md", "part/<note>.md"])
def test_verify_rejects_authenticated_nonportable_note_path(tmp_path, path):
    database, vault = _fixture(tmp_path)
    output = tmp_path / "portable.omx"
    password = "long synthetic passphrase"
    create_encrypted_export(database, vault, output, password)
    payload = _decode(output, password)
    payload["notes"][0]["path"] = path
    header = output.read_bytes()[:len(MAGIC) + 28]
    nonce = header[len(MAGIC)+16:]
    output.write_bytes(header + AESGCM(_key(password, header[len(MAGIC):len(MAGIC)+16])).encrypt(
        nonce, json.dumps(payload).encode("utf-8"), header))
    with pytest.raises(ValueError, match="note path"):
        verify_encrypted_export(output, password)


def test_verify_enforces_note_collection_limit(tmp_path, monkeypatch):
    database, vault = _fixture(tmp_path)
    output = tmp_path / "portable.omx"
    password = "long synthetic passphrase"
    create_encrypted_export(database, vault, output, password)
    import omnix.portable_backup as portable_backup
    monkeypatch.setattr(portable_backup, "MAX_NOTES_TOTAL", 8)
    with pytest.raises(ValueError, match="note collection exceeds"):
        verify_encrypted_export(output, password)


def test_export_snapshots_uncheckpointed_wal_without_plaintext_file(tmp_path):
    database, vault = _fixture(tmp_path)
    writer = sqlite3.connect(database)
    try:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("INSERT INTO example VALUES ('uncheckpointed synthetic row')")
        writer.commit()
        output = tmp_path / "portable.omx"
        before = {path.name for path in tmp_path.iterdir()}
        create_encrypted_export(database, vault, output, "long synthetic passphrase")
        assert {path.name for path in tmp_path.iterdir()} == before | {"portable.omx"}
        snapshot = base64.b64decode(_decode(output, "long synthetic passphrase")["database_b64"])
        memory = sqlite3.connect(":memory:")
        try:
            memory.deserialize(snapshot)
            assert memory.execute("SELECT value FROM example ORDER BY rowid DESC LIMIT 1").fetchone()[0] == \
                "uncheckpointed synthetic row"
        finally:
            memory.close()
    finally:
        writer.close()


@pytest.mark.skipif(os.name == "nt" and sys.version_info < (3, 13), reason="private mkdir ACL requires Windows Python 3.13")
def test_verified_archive_stages_only_to_a_new_private_directory(tmp_path):
    database, vault = _fixture(tmp_path)
    archive = tmp_path / "portable.omx"
    create_encrypted_export(database, vault, archive, "long synthetic passphrase")
    staged = tmp_path / "new-stage"
    counts = stage_encrypted_export(archive, staged, "long synthetic passphrase")
    assert counts == verify_encrypted_export(archive, "long synthetic passphrase")
    assert (staged / "Brain" / "projects" / "sample.md").read_text(encoding="utf-8") == "# Synthetic Brain note"
    assert not (staged / "Brain" / "attachments" / "excluded.bin").exists()
    assert not (staged / "secrets.json").exists()
    connection = sqlite3.connect(staged / "omnix.sqlite3")
    try:
        assert connection.execute("SELECT value FROM example").fetchone()[0] == "synthetic conversation"
    finally:
        connection.close()
    if os.name != "nt":
        assert stat.S_IMODE(staged.stat().st_mode) == 0o700
        assert stat.S_IMODE((staged / "omnix.sqlite3").stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        stage_encrypted_export(archive, staged, "long synthetic passphrase")


@pytest.mark.skipif(os.name == "nt" and sys.version_info < (3, 13), reason="private mkdir ACL requires Windows Python 3.13")
def test_offline_stage_verification_matches_exact_authenticated_scope(tmp_path):
    database, vault = _fixture(tmp_path)
    archive = tmp_path / "portable.omx"
    password = "long synthetic passphrase"
    create_encrypted_export(database, vault, archive, password)
    stage = tmp_path / "new-stage"
    stage_encrypted_export(archive, stage, password)
    assert verify_staged_export(archive, stage, password) == verify_encrypted_export(archive, password)
    assert (vault / "projects" / "sample.md").read_text(encoding="utf-8") == "# Synthetic Brain note"
    with pytest.raises(ValueError, match="authentication"):
        verify_staged_export(archive, stage, "another long passphrase")


@pytest.mark.skipif(os.name == "nt" and sys.version_info < (3, 13), reason="private mkdir ACL requires Windows Python 3.13")
def test_offline_recovery_preview_reads_exact_stage_and_core_schema_without_activation(tmp_path):
    database = tmp_path / "omnix.sqlite3"
    store = Store(database)
    try:
        session = store.new_session("Synthetic recovery")
        store.add_message(session, "user", "synthetic private message")
        store.create_job("synthetic private task")
    finally:
        store.db.close()
    vault = MarkdownVault(tmp_path / "Brain")
    vault.create("projects/recovered.md", "# Synthetic recovery note")
    archive = tmp_path / "portable.omx"
    password = "long synthetic passphrase"
    create_encrypted_export(database, vault.root, archive, password)
    stage = tmp_path / "new-stage"
    stage_encrypted_export(archive, stage, password)
    before = {(path.relative_to(stage).as_posix(), path.stat().st_mtime_ns)
              for path in stage.rglob("*") if path.is_file()}
    preview = preview_staged_recovery(archive, stage, password)
    assert preview["core_schema_recognised"] is True
    assert (preview["sessions"], preview["messages"], preview["jobs"], preview["notes"]) == (1, 1, 1, 1)
    assert {(path.relative_to(stage).as_posix(), path.stat().st_mtime_ns)
            for path in stage.rglob("*") if path.is_file()} == before
    assert not (stage / "secrets.json").exists()
    assert "synthetic private" not in json.dumps(preview)
    (stage / "Brain" / "projects" / "recovered.md").write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="notes do not match"):
        preview_staged_recovery(archive, stage, password)


@pytest.mark.skipif(os.name == "nt" and sys.version_info < (3, 13), reason="private mkdir ACL requires Windows Python 3.13")
def test_offline_recovery_preview_rejects_non_omnix_sqlite(tmp_path):
    database, vault = _fixture(tmp_path)
    archive = tmp_path / "portable.omx"
    password = "long synthetic passphrase"
    create_encrypted_export(database, vault, archive, password)
    stage = tmp_path / "new-stage"
    stage_encrypted_export(archive, stage, password)
    with pytest.raises(ValueError, match="core schema"):
        preview_staged_recovery(archive, stage, password)


@pytest.mark.skipif(os.name == "nt" and sys.version_info < (3, 13), reason="private mkdir ACL requires Windows Python 3.13")
def test_offline_stage_verification_rejects_changed_or_extra_files(tmp_path):
    database, vault = _fixture(tmp_path)
    archive = tmp_path / "portable.omx"
    password = "long synthetic passphrase"
    create_encrypted_export(database, vault, archive, password)
    stage = tmp_path / "new-stage"
    stage_encrypted_export(archive, stage, password)
    note = stage / "Brain" / "projects" / "sample.md"
    note.write_text("changed synthetic note", encoding="utf-8")
    with pytest.raises(ValueError, match="notes do not match"):
        verify_staged_export(archive, stage, password)
    note.write_text("# Synthetic Brain note", encoding="utf-8")
    (stage / "Brain" / "unexpected.txt").write_text("extra", encoding="utf-8")
    with pytest.raises(ValueError, match="unexpected file"):
        verify_staged_export(archive, stage, password)
    (stage / "Brain" / "unexpected.txt").unlink()
    # SQLite can still read a database with trailing bytes, so a semantic
    # snapshot alone must not be accepted as an exact staged copy.
    with (stage / "omnix.sqlite3").open("ab") as stream:
        stream.write(b"unverified trailing bytes")
    with pytest.raises(ValueError, match="database does not match"):
        verify_staged_export(archive, stage, password)
    (stage / "omnix.sqlite3").write_bytes(b"not a database")
    with pytest.raises((ValueError, sqlite3.DatabaseError)):
        verify_staged_export(archive, stage, password)


@pytest.mark.skipif(os.name == "nt" and sys.version_info < (3, 13), reason="private mkdir ACL requires Windows Python 3.13")
def test_staging_authenticates_before_creating_any_directory(tmp_path):
    database, vault = _fixture(tmp_path)
    archive = tmp_path / "portable.omx"
    create_encrypted_export(database, vault, archive, "long synthetic passphrase")
    staged = tmp_path / "new-stage"
    with pytest.raises(ValueError, match="authentication"):
        stage_encrypted_export(archive, staged, "another long passphrase")
    assert not staged.exists()


@pytest.mark.skipif(os.name == "nt" and sys.version_info < (3, 13), reason="private mkdir ACL requires Windows Python 3.13")
def test_staging_rejects_redirected_parent(tmp_path):
    database, vault = _fixture(tmp_path)
    archive = tmp_path / "portable.omx"
    create_encrypted_export(database, vault, archive, "long synthetic passphrase")
    (tmp_path / "actual").mkdir()
    parent = tmp_path / "redirected"
    try:
        parent.symlink_to(tmp_path / "actual", target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks unavailable")
    with pytest.raises(ValueError, match="ordinary directory"):
        stage_encrypted_export(archive, parent / "new-stage", "long synthetic passphrase")
    assert not (tmp_path / "actual" / "new-stage").exists()


@pytest.mark.skipif(os.name == "nt" and sys.version_info < (3, 13), reason="private mkdir ACL requires Windows Python 3.13")
def test_compare_stage_reports_changes_without_mutating_data(tmp_path):
    database = tmp_path / "state.sqlite3"
    store = Store(database)
    store.db.close()
    vault = MarkdownVault(tmp_path / "Brain")
    vault.write("same.md", "unchanged")
    vault.write("changed.md", "old")
    vault.write("removed.md", "old only")
    archive = tmp_path / "portable.omx"
    password = "long synthetic passphrase"
    create_encrypted_export(database, vault.root, archive, password)
    stage = tmp_path / "stage"
    stage_encrypted_export(archive, stage, password)
    vault.write("changed.md", "new")
    (vault.root / "removed.md").unlink()
    vault.write("added.md", "new only")
    before = database.read_bytes()
    result = compare_staged_recovery(archive, stage, password, database, vault.root)
    assert result["notes"] == {"current_only": 1, "recovered_only": 1, "same": 1, "different": 1}
    assert result["live_data_modified"] is False
    assert database.read_bytes() == before
    verify_staged_export(archive, stage, password)
    plan = plan_offline_recovery(archive, stage, password, database, vault.root)
    assert plan["comparison"] == result
    assert plan["live_cutover_supported"] is False
    assert plan["writes_performed"] is False
    assert "credential_store" in plan["excluded"]
    assert database.read_bytes() == before
    with pytest.raises(ValueError, match="authentication"):
        plan_offline_recovery(archive, stage, "wrong synthetic passphrase", database, vault.root)
    rollback = tmp_path / "rollback.omx"
    create_encrypted_export(database, vault.root, rollback, password)
    receipt = recovery_rollback_manifest(archive, stage, password, rollback, password)
    assert receipt["stage_verified"] is True
    assert receipt["recovery_content_sha256"] != receipt["rollback_content_sha256"]
    assert receipt["writes_performed"] is False
    with pytest.raises(ValueError, match="separate file"):
        recovery_rollback_manifest(archive, stage, password, archive, password)
    with pytest.raises(ValueError, match="authentication"):
        recovery_rollback_manifest(archive, stage, password, rollback, "wrong synthetic passphrase")
    assert database.read_bytes() == before
