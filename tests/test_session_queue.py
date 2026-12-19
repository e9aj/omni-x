"""Persistent chat follow-up queue: bounded local data and at-most-once dispatch claims."""
import json
import sqlite3
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.desktop_server import Handler
from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService
from omnix.brain import MarkdownVault


def test_queue_is_persistent_fifo_editable_reorderable_and_session_scoped(tmp_path):
    path = tmp_path / "queue.sqlite3"
    store = Store(path)
    session = store.new_session("Queue test")
    other = store.new_session("Other chat")
    first = store.add_queued_message(session, "First follow-up")
    second = store.add_queued_message(session, "Second follow-up")
    assert [item["content"] for item in store.queued_messages(session)] == ["First follow-up", "Second follow-up"]
    assert store.move_queued_message(session, second["id"], 0)[0]["id"] == second["id"]
    assert store.update_queued_message(session, first["id"], "Revised first follow-up")[1]["content"] == "Revised first follow-up"
    assert store.remove_queued_message(session, second["id"])["removed"] is True
    assert store.queued_messages(other) == []
    store.db.close()

    reopened = Store(path)
    try:
        assert reopened.queued_messages(session) == [{**first, "content": "Revised first follow-up", "position": 0, "dispatch_state": "pending"}]
    finally:
        reopened.db.close()


def test_queue_bounds_content_and_rejects_credential_patterns(tmp_path):
    store = Store(tmp_path / "queue-validation.sqlite3")
    session = store.new_session("Queue validation")
    with pytest.raises(ValueError, match="credential"):
        store.add_queued_message(session, "api_key=" + "synthetic-secret-value")
    with pytest.raises(ValueError, match="8000"):
        store.add_queued_message(session, "x" * 8001)
    with pytest.raises(ValueError, match="not found"):
        store.add_queued_message("f" * 36, "orphaned")
    for number in range(50):
        store.add_queued_message(session, f"Follow-up {number}")
    with pytest.raises(ValueError, match="full"):
        store.add_queued_message(session, "Overflow")
    store.db.close()


def test_queue_migration_backs_up_existing_data_and_api_requires_auth(monkeypatch, tmp_path):
    path = tmp_path / "legacy-queue.sqlite3"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE legacy(value TEXT)")
    db.execute("INSERT INTO legacy VALUES ('preserve')")
    db.commit()
    db.close()
    store = Store(path)
    session = store.new_session("Authenticated queue")
    store.db.close()
    backups = list(tmp_path.glob("legacy-queue.sqlite3.pre-request-budget-*.bak"))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as backup:
        assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert backup.execute("SELECT value FROM legacy").fetchone()[0] == "preserve"
        assert not backup.execute("SELECT 1 FROM sqlite_master WHERE name='session_message_queue'").fetchone()

    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-queue-token")
    api_data = tmp_path / "api-data"
    monkeypatch.setenv("OMNIX_DATA_DIR", str(api_data))
    api_store = Store()
    api_session = api_store.new_session("Authenticated queue")
    api_store.db.close()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}/v1/sessions/{api_session}/queue"
    headers = {"Authorization": "Bearer synthetic-queue-token", "Origin": "tauri://localhost"}
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(base, timeout=3)
        assert denied.value.code == 401
        req = urllib.request.Request(base, data=json.dumps({"action": "add", "content": "Queued API item"}).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=3) as response:
            item = json.load(response)["item"]
            assert item["position"] == 0
        with urllib.request.urlopen(urllib.request.Request(base, headers=headers), timeout=3) as response:
            assert json.load(response)["queue"][0]["id"] == item["id"]
        req = urllib.request.Request(base, data=json.dumps({"action": "claim", "id": item["id"]}).encode(), headers=headers, method="POST")
        with pytest.raises(urllib.error.HTTPError) as missing_content:
            urllib.request.urlopen(req, timeout=3)
        assert missing_content.value.code == 400
        req = urllib.request.Request(base, data=json.dumps({"action": "claim", "id": item["id"], "content": item["content"]}).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=3) as response:
            assert json.load(response)["claimed"] is True
        req = urllib.request.Request(base, data=json.dumps({"action": "complete", "id": item["id"]}).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=3) as response:
            assert json.load(response)["removed"] is True
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_queue_claim_rejects_non_fifo_head_and_reordering_changes_authorised_head(tmp_path):
    store = Store(tmp_path / "queue-head.sqlite3")
    session = store.new_session("FIFO head")
    first = store.add_queued_message(session, "First queued item")
    second = store.add_queued_message(session, "Second queued item")

    with pytest.raises(ValueError, match="FIFO head"):
        store.claim_queued_message(session, second["id"], second["content"])
    assert [item["dispatch_state"] for item in store.queued_messages(session)] == ["pending", "pending"]

    reordered = store.move_queued_message(session, second["id"], 0)
    assert [item["id"] for item in reordered] == [second["id"], first["id"]]
    assert store.claim_queued_message(session, second["id"], second["content"])["claimed"] is True
    with pytest.raises(ValueError, match="FIFO head"):
        store.claim_queued_message(session, first["id"], first["content"])
    store.db.close()


def test_queue_claim_is_atomic_and_restart_requires_review_before_retry(tmp_path):
    path = tmp_path / "queue-claim.sqlite3"
    store = Store(path)
    session = store.new_session("Queue claim")
    item = store.add_queued_message(session, "Potentially billable request")
    with pytest.raises(ValueError, match="content or status changed"):
        store.claim_queued_message(session, item["id"], "Different text than the reviewed message")
    assert store.queued_messages(session)[0]["dispatch_state"] == "pending"
    outcomes = []

    def claim():
        try:
            outcomes.append(store.claim_queued_message(session, item["id"], item["content"]))
        except ValueError:
            outcomes.append(None)

    threads = [threading.Thread(target=claim) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=3)
    assert sum(result is not None for result in outcomes) == 1
    with pytest.raises(ValueError, match="outcome needs review"):
        store.update_queued_message(session, item["id"], "different request")
    with pytest.raises(ValueError, match="in progress"):
        store.remove_queued_message(session, item["id"])
    store.db.close()

    reopened = Store(path)
    try:
        uncertain = reopened.queued_messages(session)[0]
        assert uncertain["dispatch_state"] == "dispatching"
        with pytest.raises(ValueError, match="content or status changed"):
            reopened.claim_queued_message(session, item["id"], item["content"])
        marked = reopened.mark_queued_message_for_review(session, item["id"])
        assert marked["updated"] is True and marked["queue"][0]["dispatch_state"] == "review"
        with pytest.raises(ValueError, match="content or status changed"):
            reopened.claim_queued_message(session, item["id"], "Changed after review", reviewed_retry=True)
        retried = reopened.claim_queued_message(session, item["id"], item["content"], reviewed_retry=True)
        assert retried["claimed"] is True and retried["queue"][0]["dispatch_state"] == "dispatching"
        assert reopened.complete_queued_message(session, item["id"])["removed"] is True
        assert reopened.queued_messages(session) == []
    finally:
        reopened.db.close()


def test_existing_text_queue_is_backed_up_and_migrated_as_pending(tmp_path):
    path = tmp_path / "existing-queue.sqlite3"
    store = Store(path)
    session = store.new_session("Existing queue")
    item = store.add_queued_message(session, "Preserved follow-up")
    store.db.execute("ALTER TABLE session_message_queue DROP COLUMN dispatch_state")
    store.db.commit()
    store.db.close()

    migrated = Store(path)
    try:
        restored = migrated.queued_messages(session)
        assert restored[0]["id"] == item["id"]
        assert restored[0]["content"] == item["content"]
        assert restored[0]["dispatch_state"] == "pending"
        backups = list(tmp_path.glob("existing-queue.sqlite3.pre-request-budget-*.bak"))
        assert len(backups) == 1
        with sqlite3.connect(backups[0]) as backup:
            assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert backup.execute("SELECT content FROM session_message_queue").fetchone()[0] == "Preserved follow-up"
            assert "dispatch_state" not in {row[1] for row in backup.execute("PRAGMA table_info(session_message_queue)")}
    finally:
        migrated.db.close()


def test_backend_startup_quarantines_interrupted_queue_send(tmp_path):
    path = tmp_path / "interrupted-queue.sqlite3"
    original = Store(path)
    session = original.new_session("Interrupted send")
    item = original.add_queued_message(session, "Synthetic request that may have reached its provider")
    original.claim_queued_message(session, item["id"], item["content"])
    original.db.close()

    recovered = Store(path)
    service = TaskService(Settings(), store=recovered)
    try:
        queued = recovered.queued_messages(session)
        assert len(queued) == 1
        assert queued[0]["id"] == item["id"]
        assert queued[0]["content"] == item["content"]
        assert queued[0]["dispatch_state"] == "review"
    finally:
        service.close()
        recovered.db.close()


def test_queued_brain_note_reference_survives_restart_and_rejects_changed_note(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "queued-note-fixture-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(tmp_path / "vault"))
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("review.md", "# Reviewed local evidence\nNo external target.\n")
    store = Store()
    session = store.new_session("Queued note")
    store.db.close()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/sessions/{session}/queue"
    headers = {"Authorization": "Bearer queued-note-fixture-token", "Origin": "tauri://localhost"}

    def post(body):
        request = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=3) as response:
            return json.load(response)

    try:
        for bad_path in ("../outside.md", "missing.md"):
            with pytest.raises(urllib.error.HTTPError) as invalid:
                post({"action": "add", "content": "Unsafe reference", "attachment_path": bad_path})
            assert invalid.value.code == 400
            invalid.value.close()
        item = post({"action": "add", "content": "Summarise this reviewed note", "attachment_path": "review.md"})["item"]
        assert item["attachment"]["path"] == "review.md"
        assert item["attachment"]["bytes"] == len(vault.read("review.md").encode("utf-8"))
        assert len(item["attachment"]["sha256"]) == 64
        with sqlite3.connect(tmp_path / "data" / "omnix.sqlite3") as db:
            row = db.execute("SELECT content,attachment_json FROM session_message_queue WHERE id=?", (item["id"],)).fetchone()
            assert "Reviewed local evidence" not in str(row)
        vault.write("review.md", "# Note changed after queueing\n")
        with pytest.raises(urllib.error.HTTPError) as stale:
            post({"action": "claim", "id": item["id"], "content": item["content"]})
        assert stale.value.code == 400
        stale.value.close()
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=3) as response:
            queued = json.load(response)["queue"]
        assert queued[0]["dispatch_state"] == "pending"
        assert queued[0]["attachment"] == item["attachment"]
        assert post({"action": "remove", "id": item["id"]})["removed"] is True
        fresh = post({"action": "add", "content": item["content"], "attachment_path": "review.md"})["item"]
        assert fresh["attachment"]["sha256"] != item["attachment"]["sha256"]
        assert post({"action": "claim", "id": fresh["id"], "content": fresh["content"]})["claimed"] is True
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
    reopened = Store(tmp_path / "data" / "omnix.sqlite3")
    try:
        recovered = reopened.queued_messages(session)
        assert recovered[0]["attachment"] == fresh["attachment"]
        assert recovered[0]["dispatch_state"] == "dispatching"
        assert reopened.recover_interrupted_queue_dispatches() == 1
        assert reopened.queued_messages(session)[0]["dispatch_state"] == "review"
    finally:
        reopened.db.close()


def test_queue_attachment_column_migration_backs_up_existing_text(tmp_path):
    path = tmp_path / "legacy-attachment-column.sqlite3"
    store = Store(path)
    session = store.new_session("Existing text queue")
    item = store.add_queued_message(session, "Preserve exact unsent text")
    store.db.execute("ALTER TABLE session_message_queue DROP COLUMN attachment_json")
    store.db.commit()
    store.db.close()
    migrated = Store(path)
    try:
        assert migrated.queued_messages(session)[0] == {**item, "attachment": None}
        backups = list(tmp_path.glob("legacy-attachment-column.sqlite3.pre-request-budget-*.bak"))
        assert len(backups) == 1
        with sqlite3.connect(backups[0]) as backup:
            assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert backup.execute("SELECT content FROM session_message_queue").fetchone()[0] == item["content"]
            assert "attachment_json" not in {column[1] for column in backup.execute("PRAGMA table_info(session_message_queue)")}
    finally:
        migrated.db.close()
