"""Persistent chat follow-up queue: bounded local data, never an approval."""
import json
import sqlite3
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.desktop_server import Handler
from omnix.store import Store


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
        assert reopened.queued_messages(session) == [{**first, "content": "Revised first follow-up", "position": 0}]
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
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
