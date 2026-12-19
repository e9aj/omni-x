"""Interrupted queue reconciliation never sends or duplicates a message."""
import json
import threading

import pytest

from omnix.queued_send_reconciliation import reconcile_queued_send
from omnix.store import Store


def queued_review(store):
    session = store.new_session("Local fixture")
    item = store.add_queued_message(session, "Exact queued text")
    store.claim_queued_message(session, item["id"], item["content"])
    store.mark_queued_message_for_review(session, item["id"])
    return session, item


def exchange(store, session, item):
    store.add_message(session, "user", item["content"])
    store.add_message(session, "assistant", "Private fixture response")
    with store.db:
        store.db.execute("UPDATE messages SET created=? WHERE session_id=? AND role='user'",
                         (item["created"] + 1, session))
        store.db.execute("UPDATE messages SET created=? WHERE session_id=? AND role='assistant'",
                         (item["created"] + 2, session))


def test_exact_review_removes_only_queue_record_and_survives_restart(tmp_path):
    path = tmp_path / "queue.sqlite"
    store = Store(path)
    try:
        session, item = queued_review(store)
        next_item = store.add_queued_message(session, "Next queued text")
        exchange(store, session, item)
        snapshot = reconcile_queued_send(store, session, item["id"], {"action": "preview"})["snapshot"]
        assert "Private fixture" not in json.dumps(snapshot)
        body = {"action": "confirm", "snapshot_sha256": snapshot["snapshot_sha256"], "confirmed": True}
        outcomes = []
        def confirm():
            try:
                outcomes.append(reconcile_queued_send(store, session, item["id"], body)["removed"])
            except ValueError:
                outcomes.append(False)
        threads = [threading.Thread(target=confirm) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=3)
        assert outcomes.count(True) == 1
        assert [q["id"] for q in store.queued_messages(session)] == [next_item["id"]]
        assert len(store.messages(session)) == 2
        event = store.db.execute("SELECT detail FROM events WHERE task_id=? AND kind='queue_send_reconciled'",
                                 (item["id"],)).fetchone()
        assert event and "Private fixture" not in event["detail"] and item["content"] not in event["detail"]
    finally:
        store.db.close()
    reopened = Store(path)
    try:
        assert [q["id"] for q in reopened.queued_messages(session)] == [next_item["id"]]
    finally:
        reopened.db.close()


def test_missing_duplicate_old_and_changed_evidence_fail_closed(tmp_path):
    store = Store(tmp_path / "guards.sqlite")
    try:
        session, item = queued_review(store)
        preview = lambda: reconcile_queued_send(store, session, item["id"], {"action": "preview"})
        with pytest.raises(ValueError, match="unique"):
            preview()
        exchange(store, session, item)
        snapshot = preview()["snapshot"]
        body = {"action": "confirm", "snapshot_sha256": snapshot["snapshot_sha256"], "confirmed": True}
        with pytest.raises(ValueError, match="confirmation"):
            reconcile_queued_send(store, session, item["id"], body | {"confirmed": False})
        store.add_message(session, "system", "Later local message")
        with pytest.raises(ValueError, match="changed"):
            reconcile_queued_send(store, session, item["id"], body)
        store.add_message(session, "user", item["content"])
        with pytest.raises(ValueError, match="unique"):
            preview()
        with store.db:
            store.db.execute("UPDATE messages SET created=? WHERE session_id=? AND role='user'",
                             (item["created"] - 1, session))
        with pytest.raises(ValueError, match="unique"):
            preview()
        other = store.new_session("Other")
        with pytest.raises(ValueError, match="FIFO"):
            reconcile_queued_send(store, other, item["id"], {"action": "preview"})
        with store.db:
            store.db.execute("UPDATE session_message_queue SET attachment_json='{}' WHERE id=?", (item["id"],))
        with pytest.raises(ValueError, match="text-only"):
            preview()
        assert store.db.execute("SELECT dispatch_state FROM session_message_queue WHERE id=?",
                                (item["id"],)).fetchone()[0] == "review"
    finally:
        store.db.close()


def test_reply_must_immediately_follow_exact_user(tmp_path):
    store = Store(tmp_path / "reply.sqlite")
    try:
        session, item = queued_review(store)
        store.add_message(session, "user", item["content"])
        store.add_message(session, "system", "Intervening record")
        store.add_message(session, "assistant", "A later response")
        with store.db:
            store.db.execute("UPDATE messages SET created=? WHERE session_id=? AND role='user'",
                             (item["created"] + 1, session))
        with pytest.raises(ValueError, match="immediately"):
            reconcile_queued_send(store, session, item["id"], {"action": "preview"})
    finally:
        store.db.close()
