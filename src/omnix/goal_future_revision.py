"""Exact, local review of a paused, untouched future milestone."""
from __future__ import annotations

import hashlib
import json

from .store import _goal_criterion_key, _goal_dispatch_checkpoint, _LEARNING_SECRET_MARKERS, _valid_goal_checkpoint_shape


def future_revision_review(goal: dict, index: int, step_id: str, criterion: str, note: str) -> dict:
    if (not isinstance(goal, dict) or goal.get("state") != "paused" or type(index) is not int
            or not _valid_goal_checkpoint_shape(goal.get("steps"), goal.get("acceptance_criteria"), goal.get("current_step"))
            or not goal["current_step"] < index < len(goal["steps"])):
        raise ValueError("pause the goal and reload its valid future milestone before review")
    step = goal["steps"][index]
    count = step.get("replan_count", 0)
    if (step["id"] != step_id or step["state"] != "pending" or step.get("job_id") is not None
            or step["attempts"] != 0 or step.get("evidence") or step.get("accepted_at")
            or step.get("prior_job_ids") or step.get("recovery_review") or step.get("result_binding")
            or step.get("_start_intent") or step.get("_retry_restore") or type(count) is not int or not 0 <= count < 3):
        raise ValueError("only untouched future milestones can be reviewed")
    if (not isinstance(criterion, str) or not criterion.strip() or len(criterion) > 500
            or not isinstance(note, str) or not 20 <= len(note.strip()) <= len(note) <= 500
            or "\x00" in criterion + note
            or _LEARNING_SECRET_MARKERS.search(criterion) or _LEARNING_SECRET_MARKERS.search(note)):
        raise ValueError("a bounded criterion and non-sensitive reason are required")
    old = next(item for item in goal["acceptance_criteria"] if item["id"] == step["criterion_ids"][0])
    key = _goal_criterion_key(criterion)
    if any(_goal_criterion_key(item["text"]) == key for item in goal["acceptance_criteria"]):
        raise ValueError("the revised criterion must be distinct from the saved criteria")
    payload = {"checkpoint": _goal_dispatch_checkpoint(goal), "index": index, "step_id": step_id,
               "criterion": criterion.strip(), "note": note.strip()}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    return {"goal_id": goal["id"], "step_index": index, "step_id": step_id, "previous_criterion": old["text"],
            "revised_criterion": criterion.strip(), "owner_note": note.strip(), "dependencies": step.get("depends_on", []),
            "dependent_steps": [s["id"] for s in goal["steps"] if step_id in s.get("depends_on", [])],
            "clears_automatic_check": bool(step.get("automatic_json_check")), "review_sha256": digest}
