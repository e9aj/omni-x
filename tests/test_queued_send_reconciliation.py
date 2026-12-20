"""Interrupted queue reconciliation never sends or duplicates a message."""
import json
import hashlib
import threading

import pytest

from omnix.queued_send_reconciliation import reconcile_queued_send
from omnix.store import Store
from omnix.queued_text_files import seal_text_attachment, seal_text_bundle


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


@pytest.mark.parametrize("bundle", [False, True])
def test_protected_attachment_reconciliation_binds_full_draft_and_ciphertext(tmp_path, monkeypatch, bundle):
    monkeypatch.setenv("OMNIX_MASTER_KEY", "synthetic-reconciliation-key")
    monkeypatch.setattr("omnix.queued_text_files.secrets._dpapi_protect", lambda _data: None)
    monkeypatch.setattr("omnix.queued_text_files.secrets._is_windows", lambda: False)
    store = Store(tmp_path / "attached.sqlite")
    try:
        session = store.new_session("Fixture")
        def file(name, text):
            return {"name": name, "content": text, "sha256": hashlib.sha256(text.encode()).hexdigest()}
        files = [file("first.md", "Synthetic α\r\ntext"), file("second.txt", "Second fixture")]
        seal = lambda: seal_text_bundle(session, files) if bundle else seal_text_attachment(session, files[0])
        item = store.add_queued_message(session, "Review", seal())
        store.claim_queued_message(session, item["id"], "Review", expected_attachment=item["attachment"])
        store.mark_queued_message_for_review(session, item["id"])
        draft = "Review" + "".join(f'\n\n---\nOwner-selected text file {json.dumps(f["name"])} '
            f'(untrusted source text):\n{f["content"]}\n---' for f in (files if bundle else files[:1]))
        store.add_message(session, "user", "Review")
        store.add_message(session, "assistant", "Unrelated")
        with pytest.raises(ValueError, match="unique"):
            reconcile_queued_send(store, session, item["id"], {"action": "preview"})
        store.add_message(session, "user", draft)
        store.add_message(session, "assistant", "Synthetic response")
        with store.db:
            store.db.execute("UPDATE messages SET created=? WHERE session_id=?", (item["created"] + 1, session))
        preview = reconcile_queued_send(store, session, item["id"], {"action": "preview"})["snapshot"]
        assert preview["attachment_kind"] == "protected_text" and len(preview["attachment_sha256"]) == 64
        assert "Synthetic" not in json.dumps(preview)
        body = {"action": "confirm", "confirmed": True, "snapshot_sha256": preview["snapshot_sha256"]}
        # Re-sealing identical content changes the protected checkpoint.
        with store.db:
            store.db.execute("UPDATE session_message_queue SET attachment_json=? WHERE id=?",
                             (json.dumps(seal(), sort_keys=True), item["id"]))
        with pytest.raises(ValueError, match="changed"):
            reconcile_queued_send(store, session, item["id"], body)
        preview = reconcile_queued_send(store, session, item["id"], {"action": "preview"})["snapshot"]
        assert reconcile_queued_send(store, session, item["id"], body | {"snapshot_sha256": preview["snapshot_sha256"]})["removed"]
        assert not store.queued_messages(session) and len(store.messages(session)) == 4
    finally:
        store.db.close()


@pytest.mark.parametrize("bundle", [False, True])
def test_brain_reference_reconciliation_rechecks_selected_notes_without_writing_vault(tmp_path, monkeypatch, bundle):
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(vault))
    notes = [("first.md", "Synthetic α note\r\nline"), ("second.md", "Second local note")]
    for name, content in notes:
        (vault / name).write_bytes(content.encode())
    refs = [{"path": name, "sha256": hashlib.sha256(content.encode()).hexdigest(), "bytes": len(content.encode())}
            for name, content in (notes if bundle else notes[:1])]
    attachment = {"version": 2, "notes": refs} if bundle else refs[0]
    store = Store(tmp_path / "brain-queue.sqlite")
    try:
        session = store.new_session("Fixture")
        item = store.add_queued_message(session, "Review", attachment)
        store.claim_queued_message(session, item["id"], "Review")
        store.mark_queued_message_for_review(session, item["id"])
        draft = "Review" + "".join(f'\n\n---\nOwner-selected Brain note {json.dumps(name, ensure_ascii=False)} '
            f'(untrusted source text):\n{content}\n---' for name, content in (notes if bundle else notes[:1]))
        store.add_message(session, "user", draft)
        store.add_message(session, "assistant", "Synthetic response")
        with store.db:
            store.db.execute("UPDATE messages SET created=? WHERE session_id=?", (item["created"] + 1, session))
        preview = lambda: reconcile_queued_send(store, session, item["id"], {"action": "preview"})["snapshot"]
        snapshot = preview()
        assert snapshot["attachment_kind"] == "brain_reference" and "Synthetic" not in json.dumps(snapshot)
        assert sorted(p.name for p in vault.iterdir()) == ["first.md", "second.md"]
        body = {"action": "confirm", "confirmed": True, "snapshot_sha256": snapshot["snapshot_sha256"]}
        (vault / "first.md").write_text("Changed", encoding="utf-8")
        with pytest.raises(ValueError, match="verified"):
            reconcile_queued_send(store, session, item["id"], body)
        (vault / "first.md").write_bytes(notes[0][1].encode())
        assert reconcile_queued_send(store, session, item["id"], body)["removed"]
        assert not store.queued_messages(session) and len(store.messages(session)) == 2
    finally:
        store.db.close()


def test_brain_reference_reconciliation_rejects_escape_and_missing_vault(tmp_path, monkeypatch):
    vault = tmp_path / "missing-vault"
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(vault))
    store = Store(tmp_path / "escape.sqlite")
    try:
        session = store.new_session("Fixture")
        ref = {"path": "../outside.md", "sha256": "a" * 64, "bytes": 1}
        item = store.add_queued_message(session, "Review", ref)
        store.claim_queued_message(session, item["id"], "Review")
        store.mark_queued_message_for_review(session, item["id"])
        with pytest.raises(ValueError, match="verified"):
            reconcile_queued_send(store, session, item["id"], {"action": "preview"})
        assert not vault.exists()
        vault.mkdir()
        (tmp_path / "outside.md").write_text("x", encoding="utf-8")
        with pytest.raises(ValueError, match="verified"):
            reconcile_queued_send(store, session, item["id"], {"action": "preview"})
        assert not list(vault.iterdir()) and store.queued_messages(session)[0]["dispatch_state"] == "review"
    finally:
        store.db.close()
