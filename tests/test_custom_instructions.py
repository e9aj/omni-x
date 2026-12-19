import sqlite3

import pytest

from omnix.custom_instructions import (
    instruction_history, instruction_request, preview_instruction_edit, resolve_instructions, save_instruction_edit,
)
from omnix.store import Store


def save(store, scope, content=None, restored_from=None):
    preview = preview_instruction_edit(store, scope, content, restored_from)
    return save_instruction_edit(store, scope, content, restored_from, preview["expected_revision"], preview["review_sha256"])


def test_explicit_ancestors_versioning_rollback_and_clear(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    try:
        save(store, [], "Use UK English.")
        save(store, ["Workspace"], "Prefer short answers.")
        save(store, ["workspace", "project"], "Include test evidence.")
        save(store, ["other"], "Unrelated preference.")
        result = resolve_instructions(store, ["WORKSPACE", "Project", "Team", "Agent", "Task"])
        assert [item["level"] for item in result["entries"]] == ["global", "workspace", "project", "team", "agent", "task"]
        assert [item["revision"] for item in result["entries"]] == [1, 1, 1, 0, 0, 0]
        assert "Unrelated" not in result["draft"]
        save(store, ["workspace"], "Use tables.")
        save(store, ["workspace"], restored_from=1)
        assert resolve_instructions(store, ["workspace"])["entries"][1]["content"] == "Prefer short answers."
        save(store, ["workspace"], "")
        history = instruction_history(store, ["workspace"])["versions"]
        assert [row["revision"] for row in history] == [4, 3, 2, 1]
        assert history[1]["restored_from"] == 1
        assert resolve_instructions(store, ["workspace"])["resolution_sha256"] != result["resolution_sha256"]
    finally:
        store.db.close()


def test_review_conflicts_invalid_input_and_policy_boundary(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    try:
        preview = preview_instruction_edit(store, ["workspace"], "Use tables.")
        save(store, ["workspace"], "Another edit.")
        with pytest.raises(ValueError, match="changed"):
            save_instruction_edit(store, ["workspace"], "Use tables.", None, preview["expected_revision"], preview["review_sha256"])
        with pytest.raises(ValueError, match="changed"):
            save_instruction_edit(store, ["workspace"], "Tampered", None, 1, "0" * 64)
        for value in ("password=synthetic-secret", "x" * 2001, "bad\x00text"):
            with pytest.raises(ValueError):
                preview_instruction_edit(store, [], value)
        for scope in (["a", ".."], ["a"] * 6, ["a/b"], [" a"], [False]):
            with pytest.raises(ValueError):
                resolve_instructions(store, scope)
        with pytest.raises(ValueError):
            instruction_request(store, {"action": "save", "scope": [], "confirmed": False})
        assert "cannot override safety, permissions, privacy, provider policy" in resolve_instructions(store, ["workspace"])["draft"]
    finally:
        store.db.close()


def test_history_pagination_and_integrity_fail_closed(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    try:
        for index in range(28):
            save(store, [], f"Version {index}")
        page = instruction_history(store, [])
        assert len(page["versions"]) == 25 and page["next_before"] == 4
        assert [row["revision"] for row in instruction_history(store, [], page["next_before"])["versions"]] == [3, 2, 1]
        store.db.execute("UPDATE custom_instruction_versions SET content='tampered' WHERE scope_key='[]' AND revision=28")
        store.db.commit()
        with pytest.raises(ValueError, match="integrity"):
            resolve_instructions(store, [])
    finally:
        store.db.close()


def test_existing_store_is_backed_up_before_additive_migration(tmp_path):
    path = tmp_path / "state.sqlite3"
    store = Store(path)
    store.db.execute("DROP TABLE custom_instruction_versions")
    store.db.execute("CREATE TABLE retained_fixture (value TEXT)")
    store.db.execute("INSERT INTO retained_fixture VALUES ('preserved')")
    store.db.commit()
    store.db.close()
    migrated = Store(path)
    try:
        backups = list(tmp_path.glob("state.sqlite3.pre-request-budget-*.bak"))
        assert len(backups) == 1
        backup = sqlite3.connect(backups[0])
        try:
            assert backup.execute("SELECT value FROM retained_fixture").fetchone()[0] == "preserved"
            assert not backup.execute("SELECT 1 FROM sqlite_master WHERE name='custom_instruction_versions'").fetchone()
        finally:
            backup.close()
        assert migrated.db.execute("SELECT value FROM retained_fixture").fetchone()[0] == "preserved"
        save(migrated, [], "Local preference.")
    finally:
        migrated.db.close()


def test_request_round_trip_requires_review_and_explicit_confirmation(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    try:
        scope = ["local", "example"]
        preview = instruction_request(store, {"action": "preview", "scope": scope, "content": "Include a summary.", "restored_from": None})
        request = {"action": "save", "scope": scope, "content": preview["content"], "restored_from": None,
                   "expected_revision": preview["expected_revision"], "review_sha256": preview["review_sha256"], "confirmed": False}
        with pytest.raises(ValueError):
            instruction_request(store, request)
        assert not instruction_request(store, {"action": "resolve", "scope": scope})["draft"]
        request["confirmed"] = True
        assert instruction_request(store, request)["revision"] == 1
        result = instruction_request(store, {"action": "resolve", "scope": scope})
        assert "Include a summary." in result["draft"]
        with pytest.raises(ValueError, match="changed"):
            instruction_request(store, request)
        with pytest.raises(ValueError):
            instruction_request(store, {"action": "resolve", "scope": scope, "execute": True})
    finally:
        store.db.close()
