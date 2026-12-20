"""Owner-reviewed removal of an exact queue item represented in local history."""
import hashlib
import json
import math
import os
import re
import time
from pathlib import Path


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def _expected_user_content(session_id, head):
    """Reconstruct only explicitly queued, verified local attachment content."""
    if not head["attachment_json"]:
        return head["content"], {}
    from .queued_text_files import open_text_attachment, open_text_bundle
    try:
        attachment = json.loads(head["attachment_json"])
        version = attachment.get("version") if isinstance(attachment, dict) else None
        if type(version) is int and version in (3, 4):
            opened = (open_text_bundle if version == 4 else open_text_attachment)(session_id, attachment)
            files = opened["files"] if version == 4 else [opened]
            label, kind = "text file", "protected_text"
        else:
            from .brain import MarkdownVault
            from .queued_attachments import queued_note_references
            references = queued_note_references(attachment)
            root = Path(os.environ.get("OMNIX_VAULT_DIR", str(Path.home() / "OMNI-X" / "Brain")))
            vault = MarkdownVault(root, create=False)
            files = []
            for reference in references:
                content = vault.read(reference["path"], max_bytes=reference["bytes"])
                encoded = content.encode("utf-8")
                if len(encoded) != reference["bytes"] or hashlib.sha256(encoded).hexdigest() != reference["sha256"]:
                    raise ValueError("The queued Brain note changed.")
                files.append({"path": reference["path"], "content": content})
            label, kind = "Brain note", "brain_reference"
        # Match the exact frontend draft format and the saved attachment order.
        sections = [f'\n\n---\nOwner-selected {label} {json.dumps(file["path"], ensure_ascii=False)} '
                    f'(untrusted source text):\n{file["content"]}\n---' for file in files]
        return head["content"] + "".join(sections), {"attachment_kind": kind,
            "attachment_sha256": _digest(head["attachment_json"])}
    except (ValueError, TypeError, KeyError, AttributeError, OSError, UnicodeError):
        raise ValueError("Only text-only or verified local attachments can be reconciled.") from None


def reconcile_queued_send(store, session_id, ident, body):
    if (not isinstance(session_id, str) or not re.fullmatch(r"[a-fA-F0-9-]{1,64}", session_id)
            or not isinstance(ident, str) or not re.fullmatch(r"[a-f0-9-]{36}", ident)
            or not isinstance(body, dict) or not isinstance(body.get("action"), str)
            or body["action"] not in {"preview", "confirm"}):
        raise ValueError("Invalid queued-send review request.")
    confirm = body["action"] == "confirm"
    if (set(body) != ({"action", "snapshot_sha256", "confirmed"} if confirm else {"action"})
            or confirm and (body["confirmed"] is not True or not isinstance(body["snapshot_sha256"], str)
                            or not re.fullmatch(r"[0-9a-f]{64}", body["snapshot_sha256"]))):
        raise ValueError("Invalid queued-send review confirmation.")
    with store._lock:
        db = store.db
        db.execute("BEGIN IMMEDIATE" if confirm else "BEGIN")
        try:
            head = db.execute("""SELECT id,content,created,dispatch_state,attachment_json FROM session_message_queue
                WHERE session_id=? ORDER BY position,created,id LIMIT 1""", (session_id,)).fetchone()
            if not head or head["id"] != ident or head["dispatch_state"] != "review":
                raise ValueError("Only the FIFO head awaiting review can be reconciled.")
            if (not isinstance(head["content"], str) or not head["content"].strip() or len(head["content"]) > 8000
                    or type(head["created"]) not in (int, float) or not math.isfinite(head["created"])
                    or head["created"] <= 0):
                raise ValueError("The queued message checkpoint is invalid.")
            expected_content, attachment_binding = _expected_user_content(session_id, head)
            matches = db.execute("""SELECT id,role,content,created FROM messages
                WHERE session_id=? AND role='user' AND content=? AND created>? ORDER BY id LIMIT 2""",
                (session_id, expected_content, head["created"])).fetchall()
            if len(matches) != 1:
                raise ValueError("A unique later exact user message is required for reconciliation.")
            user = matches[0]
            reply = db.execute("""SELECT id,role,content,created FROM messages WHERE session_id=? AND id>?
                ORDER BY id LIMIT 1""", (session_id, user["id"])).fetchone()
            if (not reply or reply["role"] != "assistant" or not isinstance(reply["content"], str)
                    or not reply["content"].strip() or len(reply["content"]) > 1_000_000
                    or type(user["created"]) not in (int, float)
                    or type(reply["created"]) not in (int, float) or not math.isfinite(user["created"])
                    or not math.isfinite(reply["created"]) or reply["created"] < user["created"]):
                raise ValueError("The exact user message has no immediately following saved assistant response.")
            latest = db.execute("SELECT MAX(id) FROM messages WHERE session_id=?", (session_id,)).fetchone()[0]
            snapshot = {"session_id": session_id, "queue_id": ident, "queue_created": head["created"],
                        "user_message_id": user["id"], "assistant_message_id": reply["id"],
                        "user_created": user["created"], "assistant_created": reply["created"],
                        "latest_message_id": latest, "provenance": "local_history_not_provider_confirmation",
                        **attachment_binding}
            snapshot["snapshot_sha256"] = _digest([snapshot, head["content"], user["content"], reply["content"]])
            if confirm:
                if body["snapshot_sha256"] != snapshot["snapshot_sha256"]:
                    raise ValueError("The queue or conversation changed. Review the saved exchange again.")
                db.execute("DELETE FROM session_message_queue WHERE session_id=? AND id=? AND dispatch_state='review'",
                           (session_id, ident))
                store._normalise_queue(session_id)
                db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'queue_send_reconciled',?,?)",
                           (ident, json.dumps(snapshot, sort_keys=True), time.time()))
            db.commit()
        except Exception:
            db.rollback()
            raise
    return {"removed": confirm, "snapshot": snapshot, "queue": store.queued_messages(session_id) if confirm else None}
