import json
import sqlite3
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from omnix.config import Settings
from omnix.desktop_server import Handler
from omnix.store import Store
from omnix.task_service import TaskService


def test_workforce_versions_migrate_with_backup_and_backfill(tmp_path: Path):
    path = tmp_path / "history.sqlite3"
    store = Store(path)
    team = store.save_workforce("Synthetic team", [{"role": "Reader", "prompt": "Original instruction"}], "initial context")
    store.db.execute("DROP TABLE workforce_versions")
    store.db.commit()
    store.db.close()

    migrated = Store(path)
    history = migrated.workforce_history(team)
    assert len(history["versions"]) == 1
    assert history["versions"][0]["current"] is True
    assert history["versions"][0]["tasks"][0]["prompt"] == "Original instruction"
    backups = list(tmp_path.glob("history.sqlite3.pre-request-budget-*.bak"))
    assert len(backups) == 1
    backup = sqlite3.connect(backups[0])
    try:
        assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not backup.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='workforce_versions'").fetchone()
        assert backup.execute("SELECT name FROM workforce WHERE id=?", (team,)).fetchone()[0] == "Synthetic team"
    finally:
        backup.close()
        migrated.db.close()


def test_existing_workforce_history_adds_proposal_reference_with_backup(tmp_path: Path):
    path = tmp_path / "proposal-column.sqlite3"
    store = Store(path)
    team = store.save_workforce("Synthetic team", [{"role": "Reader", "prompt": "Original instruction"}], "initial context")
    store.db.execute("ALTER TABLE workforce_versions DROP COLUMN learning_proposal_id")
    store.db.commit()
    store.db.close()

    migrated = Store(path)
    columns = {row["name"] for row in migrated.db.execute("PRAGMA table_info(workforce_versions)")}
    assert "learning_proposal_id" in columns
    assert migrated.workforce_history(team)["versions"][0]["learning_proposal_id"] is None
    backups = list(tmp_path.glob("proposal-column.sqlite3.pre-request-budget-*.bak"))
    assert len(backups) == 1
    backup = sqlite3.connect(backups[0])
    try:
        assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        backup_columns = {row[1] for row in backup.execute("PRAGMA table_info(workforce_versions)")}
        assert "learning_proposal_id" not in backup_columns
    finally:
        backup.close()
        migrated.db.close()


def test_workforce_history_is_capped_and_removed_with_team(tmp_path: Path):
    store = Store(tmp_path / "bounded-history.sqlite3")
    ident = store.save_workforce("Synthetic team", [{"role": "Reader", "prompt": "Version 0"}], "context 0")
    current = next(team for team in store.workforce() if team["id"] == ident)
    for index in range(1, 55):
        store.update_workforce(ident, "Synthetic team", [{"role": "Reader", "prompt": f"Version {index}"}], f"context {index}", current["revision"])
        current = next(team for team in store.workforce() if team["id"] == ident)
    history = store.workforce_history(ident)
    assert len(history["versions"]) == history["limit"] == 50
    assert history["versions"][0]["current"] and history["current_revision"] == current["revision"]
    assert {item["tasks"][0]["prompt"] for item in history["versions"]} == {f"Version {index}" for index in range(5, 55)}
    assert store.delete_workforce(ident)
    assert store.db.execute("SELECT COUNT(*) FROM workforce_versions WHERE team_id=?", (ident,)).fetchone()[0] == 0
    store.db.close()


def test_workforce_history_rejects_modified_snapshot(tmp_path: Path):
    store = Store(tmp_path / "integrity.sqlite3")
    ident = store.save_workforce("Synthetic team", [{"role": "Reader", "prompt": "Original instruction"}], "initial context")
    store.db.execute("UPDATE workforce_versions SET definition_json=? WHERE team_id=?", (json.dumps({"tasks": [{"role": "Reader", "prompt": "Tampered instruction"}], "shared_context": "initial context"}), ident))
    store.db.commit()
    with pytest.raises(ValueError, match="integrity check failed"):
        store.workforce_history(ident)
    store.db.close()


def test_authenticated_workforce_history_compare_and_restore_is_cas_protected(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-workforce-history-token")
    monkeypatch.setattr("omnix.desktop_server.Store", lambda *_args, **_kwargs: pytest.fail("history route must reuse TaskService-owned store"))
    store = Store(tmp_path / "history-api.sqlite3")
    service = TaskService(Settings(), store=store)
    team_id = service.save_workforce("Original team", [{"role": "Researcher", "prompt": "Original instruction", "allowed_tools": ["read_file"]}], "Original context")
    original = next(team for team in store.workforce() if team["id"] == team_id)
    service.update_workforce(team_id, "Edited team", [{"role": "Researcher", "prompt": "Edited instruction", "allowed_tools": ["read_file"]}], "Edited context", original["revision"])
    edited = next(team for team in store.workforce() if team["id"] == team_id)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = service
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/workforce/{team_id}/history"
    headers = {"Authorization": "Bearer synthetic-workforce-history-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url), timeout=3)
        assert denied.value.code == 401
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=3) as response:
            history = json.load(response)
        assert history["team_id"] == team_id and len(history["versions"]) == 2
        previous = next(version for version in history["versions"] if not version["current"])
        assert previous["tasks"][0]["prompt"] == "Original instruction"
        assert previous["shared_context"] == "Original context"
        assert "Original instruction" not in json.dumps({key: value for key, value in history.items() if key != "versions"})

        body = {"action": "restore", "version_revision": previous["revision"], "expected_revision": edited["revision"]}
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/v1/workforce/{team_id}", data=json.dumps(body).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=3) as response:
            restored = json.load(response)
        assert restored["restored"] is True
        team = restored["workforce"]
        assert team["id"] == team_id and team["name"] == "Original team"
        assert team["tasks"][0]["prompt"] == "Original instruction" and team["shared_context"] == "Original context"
        assert team["revision"] != edited["revision"]
        assert len(store.workforce_history(team_id)["versions"]) == 3

        stale = {"action": "restore", "version_revision": edited["revision"], "expected_revision": edited["revision"]}
        stale_request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/v1/workforce/{team_id}", data=json.dumps(stale).encode(), headers=headers, method="POST")
        with pytest.raises(urllib.error.HTTPError) as conflict:
            urllib.request.urlopen(stale_request, timeout=3)
        assert conflict.value.code == 400
        assert next(item for item in store.workforce() if item["id"] == team_id)["revision"] == team["revision"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        service.close()
        store.db.close()


def test_proposal_application_is_approved_role_scoped_and_versioned(tmp_path: Path):
    store = Store(tmp_path / "proposal-history.sqlite3")
    service = TaskService(Settings(), store=store)
    team_id = service.save_workforce("Synthetic team", [{"role": "Reader", "prompt": "Original instruction", "allowed_tools": ["read_file"]}], "synthetic context")
    current = next(team for team in store.workforce() if team["id"] == team_id)
    parent = store.create_job("synthetic parent")
    child = store.create_job("synthetic child prompt", parent_job_id=parent, delegation_role="Reader")
    assert store.finish_job(child, "completed", result="synthetic result")
    review = store.evaluate_task_learning(child, 5, "synthetic feedback", "Use a concise answer and state uncertainty.")
    proposed = [{**current["tasks"][0], "prompt": review["instruction_proposal"]}]
    with pytest.raises(ValueError, match="approved"):
        service.update_workforce(team_id, current["name"], proposed, current["shared_context"], current["revision"], review["id"])
    store.decide_task_learning(review["id"], "approved")
    with pytest.raises(ValueError, match="must contain the approved proposal"):
        service.update_workforce(team_id, current["name"], current["tasks"], current["shared_context"], current["revision"], review["id"])
    service.update_workforce(team_id, current["name"], proposed, current["shared_context"], current["revision"], review["id"])
    history = store.workforce_history(team_id)
    applied = next(item for item in history["versions"] if item["current"])
    assert applied["learning_proposal_id"] == review["id"]
    assert applied["tasks"][0]["prompt"] == review["instruction_proposal"]
    assert applied["tasks"][0]["allowed_tools"] == ["read_file"]
    assert history["versions"][1]["learning_proposal_id"] is None
    service.close()
    store.db.close()
