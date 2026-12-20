"""Review a failed owner-configured content check before pausing a Goal milestone."""

import hashlib
import json
import re

from .goal_result_check import configured_goal_json_check, configured_goal_json_criterion


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def failure_snapshot(store, ident, step_id, job_id):
    """Read the exact current result and check without exposing the result text."""
    from .store import _valid_goal_checkpoint_shape, _LEARNING_SECRET_MARKERS

    valid_id = lambda v: isinstance(v, str) and bool(re.fullmatch(r"[0-9a-f-]{36}", v))
    if not all(map(valid_id, (ident, step_id, job_id))):
        raise ValueError("Invalid milestone review identifiers.")
    row = store.db.execute("SELECT state,current_step,steps_json,acceptance_json FROM goals WHERE id=?", (ident,)).fetchone()
    if not row or row["state"] not in {"active", "paused"}:
        raise ValueError("The goal is not awaiting milestone review.")
    steps, criteria, index = json.loads(row["steps_json"]), json.loads(row["acceptance_json"]), row["current_step"]
    if not _valid_goal_checkpoint_shape(steps, criteria, index):
        raise ValueError("The goal checkpoint is invalid.")
    step = steps[index]
    config = step.get("automatic_json_check")
    if (step["id"] != step_id or step.get("job_id") != job_id or step["state"] != "completed"
            or not isinstance(config, dict) or config.get("criterion_id") != step["criterion_ids"][0]
            or configured_goal_json_criterion(config) != criteria[index]["text"]
            or _LEARNING_SECRET_MARKERS.search(config["pointer"])
            or _LEARNING_SECRET_MARKERS.search(config["expected_json"])):
        raise ValueError("The configured milestone changed or is unavailable.")
    job = store.db.execute("SELECT state,result FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not job or job["state"] != "completed" or not isinstance(job["result"], str) or not job["result"].strip():
        raise ValueError("The saved result is unavailable.")
    status = configured_goal_json_check(job["result"], config)
    if status not in {"different", "path_missing", "not_valid_json"}:
        raise ValueError("The configured check has not failed.")
    snapshot = {"goal_id": ident, "step_id": step_id, "job_id": job_id, "step_index": index,
                "goal_state": row["state"], "criterion": criteria[index]["text"], "check": config,
                "result_sha256": hashlib.sha256(job["result"].encode()).hexdigest(), "status": status}
    snapshot["review_sha256"] = _digest(snapshot)
    return snapshot


def goal_failed_check_review(store, ident, body):
    if (not isinstance(body, dict) or body.get("action") not in ("preview", "reject")
            or set(body) != ({"action", "step_id", "job_id"} if body["action"] == "preview" else
                            {"action", "step_id", "job_id", "review_sha256", "confirmed"})):
        raise ValueError("Invalid failed-check review request.")
    with store._lock:
        snapshot = failure_snapshot(store, ident, body["step_id"], body["job_id"])
        if body["action"] == "preview":
            return {"review": snapshot}
        if body["confirmed"] is not True or body["review_sha256"] != snapshot["review_sha256"]:
            raise ValueError("The failed-check review changed or was not confirmed.")
        reason = (f"Owner reviewed the configured content check ({snapshot['status']}). "
                  "Revise the milestone to address the checked result before resuming.")
        goal = store.reject_goal_step(ident, snapshot["step_index"], body["step_id"], body["job_id"], reason,
                                      _check_review_sha256=snapshot["review_sha256"])
        return {"goal": goal, "task_id": None, "continued": False}
