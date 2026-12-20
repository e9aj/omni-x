"""Bounded metadata for an owner-created workflow skill candidate."""
import json
import re

from .skill_revision_history import valid_skill_name


def workflow_candidate_detail(workflow_id, definition_sha256, outcome_sha256, skill_sha256):
    if (not isinstance(workflow_id, str) or not re.fullmatch(r"[a-f0-9-]{36}", workflow_id)
            or any(not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value)
                   for value in (definition_sha256, outcome_sha256, skill_sha256))):
        raise ValueError("Workflow skill provenance is invalid.")
    return json.dumps({"workflow_id": workflow_id, "definition_sha256": definition_sha256,
                       "outcome_sha256": outcome_sha256, "skill_sha256": skill_sha256},
                      sort_keys=True, separators=(",", ":"))


def workflow_candidate_history(store, name):
    if not valid_skill_name(name):
        raise ValueError("Skill name is invalid.")
    with store._lock:
        rows = store.db.execute("SELECT detail FROM skill_events WHERE skill=? AND event='workflow-candidate-created' ORDER BY id DESC LIMIT 2", (name,)).fetchall()
    if not rows:
        return None
    if len(rows) != 1:
        raise ValueError("Workflow skill provenance is ambiguous.")
    try:
        data = json.loads(rows[0]["detail"])
        if set(data) != {"workflow_id", "definition_sha256", "outcome_sha256", "skill_sha256"} or workflow_candidate_detail(**data) != rows[0]["detail"]:
            raise ValueError
    except (ValueError, TypeError, KeyError):
        raise ValueError("Workflow skill provenance is invalid.") from None
    return data


def workflow_source_status(store, provenance):
    """Check recorded evidence without replaying the workflow or exposing its content."""
    if provenance is None:
        return "unrecorded"
    try:
        source = store.workflow_skill_candidate(provenance["workflow_id"])
    except (ValueError, KeyError, TypeError):
        return "unavailable"
    if source["sha256"] != provenance["definition_sha256"] or source["outcome_sha256"] != provenance["outcome_sha256"]:
        return "changed"
    return "current"
