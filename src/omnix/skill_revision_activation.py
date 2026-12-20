"""Review and switch a retained local instruction-only skill revision."""
import hashlib
import json
import re
import sqlite3
from pathlib import Path

from .skill_revision_history import revision_detail, valid_skill_name
from .skills_manager import _metadata


def _review_locked(manager, store, name):
    if not valid_skill_name(name):
        raise ValueError("Invalid skill revision name.")
    with store._lock:
        rows = store.db.execute(
            "SELECT id,detail FROM skill_events WHERE skill=? AND event='revision-staged' ORDER BY id DESC LIMIT 2",
            (name,)).fetchall()
    if len(rows) != 1:
        raise ValueError("An unambiguous recorded direct revision is required.")
    try:
        detail = json.loads(rows[0]["detail"])
        if (set(detail) != {"source_name", "source_sha256", "revision_sha256"}
                or revision_detail(detail["source_name"], detail["source_sha256"], detail["revision_sha256"]) != rows[0]["detail"]):
            raise ValueError
    except (TypeError, ValueError, KeyError):
        raise ValueError("Invalid revision lineage.") from None
    source = detail["source_name"]
    if source == name:
        raise ValueError("Invalid revision parent.")
    manager.state = manager._load_state()
    records = {item.name: item for item in manager.browse()}
    if source not in records or name not in records or not records[source].enabled or records[name].enabled:
        raise ValueError("The parent must be enabled and the revision disabled.")
    contents, snapshots = {}, {}
    for skill, digest in ((source, detail["source_sha256"]), (name, detail["revision_sha256"])):
        if Path(records[skill].path) != manager.install_root / skill / "SKILL.md":
            raise ValueError("Both versions must be local workspace skills.")
        snapshot = manager.validate_enable(skill, digest)
        files = snapshot["manifest"]["files"]
        metadata = _metadata(snapshot["content"])
        if (len(files) != 1 or files[0]["path"] != "SKILL.md" or files[0]["type"] != "file"
                or not snapshot["content"].startswith(f"---\nname: {skill}\ndescription: ")
                or any(metadata[key] for key in ("permissions", "credentials", "dependencies"))):
            raise PermissionError("Only local instruction-only versions can be switched.")
        snapshots[skill] = snapshot
        contents[skill] = snapshot["content"]
    prior = manager.state.get(source, {})
    if (prior.get("reviewed_manifest_version") != 1 or prior.get("reviewed_sha256") != detail["source_sha256"]
            or prior.get("reviewed_manifest") != snapshots[source]["manifest"]):
        raise PermissionError("The parent does not have an exact current enable review.")
    review = {"revision_name": name, "revision_sha256": detail["revision_sha256"],
              "source_name": source, "source_sha256": detail["source_sha256"], "lineage_event_id": rows[0]["id"]}
    canonical = json.dumps(review, sort_keys=True, separators=(",", ":")).encode()
    review["review_sha256"] = hashlib.sha256(canonical).hexdigest()
    return review, contents, snapshots[name]["manifest"]


def skill_activation_review(manager, store, name):
    with manager._state_lock:
        review, contents, _ = _review_locked(manager, store, name)
        return {"review": review, "contents": contents, "policy_changed": False}


def activate_skill_revision(manager, store, name, expected_sha256, confirmed, approve):
    if confirmed is not True or not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise ValueError("Exact revision switch review and confirmation are required.")
    with manager._state_lock:
        review, _, _ = _review_locked(manager, store, name)
        if review["review_sha256"] != expected_sha256:
            raise PermissionError("The skill switch changed. Review it again.")
    if not approve(f"Disable {review['source_name']} SHA-256 {review['source_sha256']} and enable "
                   f"{name} SHA-256 {review['revision_sha256']}"):
        raise PermissionError("Skill switch approval was denied.")
    with manager._state_lock:
        current, _, manifest = _review_locked(manager, store, name)
        if current != review:
            raise PermissionError("The skill switch changed during approval.")
        previous = manager.state
        updated = {key: dict(value) for key, value in previous.items()}
        updated[review["source_name"]]["enabled"] = False
        updated.setdefault(name, {}).update({"enabled": True, "reviewed_sha256": review["revision_sha256"],
                                            "reviewed_manifest_version": 1, "reviewed_manifest": manifest})
        manager.state = updated
        try:
            manager._save_state()
        except Exception:
            manager.state = previous
            raise
    recorded = False
    try:
        store.record_skill_event(name, "revision-activated", json.dumps(review, sort_keys=True, separators=(",", ":")))
        recorded = True
    except sqlite3.Error:
        pass
    return {"review": review, "activated": True, "history_recorded": recorded}
