"""Owner-reviewed switching between an exact local skill revision and its parent."""

import hashlib
import json
from pathlib import Path
import re
import sqlite3

from .skill_revision_history import revision_detail, valid_skill_name
from .skills_manager import _metadata


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def _review_locked(manager, store, name):
    if not valid_skill_name(name):
        raise ValueError("Skill revision name is invalid.")
    with store._lock:
        rows = store.db.execute("""SELECT id,detail FROM skill_events
            WHERE skill=? AND event='revision-staged' ORDER BY id DESC LIMIT 2""", (name,)).fetchall()
    if len(rows) != 1:
        raise ValueError("An unambiguous recorded direct revision is required.")
    try:
        detail = json.loads(rows[0]["detail"])
        if (set(detail) != {"source_name", "source_sha256", "revision_sha256"}
                or revision_detail(detail["source_name"], detail["source_sha256"], detail["revision_sha256"]) != rows[0]["detail"]):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        raise ValueError("Recorded revision lineage is invalid.") from None
    source = detail["source_name"]
    if source == name:
        raise ValueError("The recorded parent is invalid.")
    manager.state = manager._load_state()
    records = {item.name: item for item in manager.browse()}
    contents = {}
    for skill, digest in ((source, detail["source_sha256"]), (name, detail["revision_sha256"])):
        record = records.get(skill)
        if not record or Path(record.path) != manager.install_root / skill / "SKILL.md":
            raise ValueError("Both versions must be retained local workspace skills.")
        snapshot = manager.validate_enable(skill, digest)
        files = snapshot["manifest"]["files"]
        metadata = _metadata(snapshot["content"])
        state = manager.state.get(skill, {})
        if (len(files) != 1 or files[0]["path"] != "SKILL.md" or files[0]["type"] != "file"
                or not snapshot["content"].startswith(f"---\nname: {skill}\ndescription: ")
                or any(metadata[key] for key in ("permissions", "credentials", "dependencies"))
                or state.get("reviewed_manifest_version") != 1 or state.get("reviewed_sha256") != digest
                or state.get("reviewed_manifest") != snapshot["manifest"]):
            raise PermissionError("Both instruction-only versions must have an exact prior enable review.")
        contents[skill] = snapshot["content"]
    if not records[name].enabled:
        raise ValueError("The recorded revision must currently be enabled.")
    if records[source].enabled:
        raise PermissionError("The retained parent is already enabled. Review the active skills before rollback.")
    review = {"revision_name": name, "revision_sha256": detail["revision_sha256"], "source_name": source,
              "source_sha256": detail["source_sha256"], "source_enabled": records[source].enabled,
              "lineage_event_id": rows[0]["id"]}
    review["review_sha256"] = _digest(review)
    return review, contents


def skill_rollback_review(manager, store, name):
    with manager._state_lock:
        review, contents = _review_locked(manager, store, name)
        return {"review": review, "contents": contents, "policy_changed": False}


def rollback_skill_revision(manager, store, name, expected_sha256, confirmed, approve):
    if (confirmed is not True or not isinstance(expected_sha256, str)
            or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256)):
        raise ValueError("Exact rollback review and confirmation are required.")
    with manager._state_lock:
        review, _ = _review_locked(manager, store, name)
        if review["review_sha256"] != expected_sha256:
            raise PermissionError("The skill rollback changed; review it again.")
    if not approve(f"Disable skill {name} SHA-256 {review['revision_sha256']} and enable retained parent "
                   f"{review['source_name']} SHA-256 {review['source_sha256']}"):
        raise PermissionError("Skill rollback approval was denied.")
    with manager._state_lock:
        current, _ = _review_locked(manager, store, name)
        if current != review:
            raise PermissionError("The skill rollback changed during approval; review it again.")
        previous = manager.state
        updated = {key: dict(value) for key, value in previous.items()}
        updated[name]["enabled"] = False
        updated[review["source_name"]]["enabled"] = True
        manager.state = updated
        try:
            manager._save_state()
        except Exception:
            manager.state = previous
            raise
    recorded = False
    try:
        store.record_skill_event(name, "revision-rolled-back", json.dumps(review, sort_keys=True, separators=(",", ":")))
        recorded = True
    except sqlite3.Error:
        pass
    return {"review": review, "rolled_back": True, "history_recorded": recorded}
