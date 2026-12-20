"""Review a failed owner-configured content check before pausing a Goal milestone."""

import hashlib
import json
import re

from .goal_result_check import configured_goal_json_check, configured_goal_json_criterion


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def failure_snapshot(store, ident, step_id, job_id, *, rejected=False):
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
    if (step["id"] != step_id or step.get("job_id") != job_id or step["state"] != ("rejected" if rejected else "completed")
            or (rejected and row["state"] != "paused")
            or not isinstance(config, dict) or config.get("criterion_id") != step["criterion_ids"][0]
            or configured_goal_json_criterion(config) != criteria[index]["text"]
            or _LEARNING_SECRET_MARKERS.search(config["pointer"])
            or _LEARNING_SECRET_MARKERS.search(config["expected_json"])):
        raise ValueError("The configured milestone changed or is unavailable.")
    job = store.db.execute("SELECT state,result,policy_json,parent_job_id FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not job or job["state"] != "completed" or not isinstance(job["result"], str) or not job["result"].strip():
        raise ValueError("The saved result is unavailable.")
    policy = json.loads(job["policy_json"] or "{}")
    if (not isinstance(policy, dict) or job["parent_job_id"] is not None
            or policy.get("goal_id") != ident or policy.get("goal_step_id") != step_id):
        raise ValueError("The saved result is not bound to this milestone.")
    status = configured_goal_json_check(job["result"], config)
    if status not in {"different", "path_missing", "not_valid_json"}:
        raise ValueError("The configured check has not failed.")
    snapshot = {"goal_id": ident, "step_id": step_id, "job_id": job_id, "step_index": index,
                "goal_state": row["state"], "criterion": criteria[index]["text"], "check": config,
                "result_sha256": hashlib.sha256(job["result"].encode()).hexdigest(), "status": status}
    snapshot["review_sha256"] = _digest(snapshot)
    return snapshot


def check_binding(snapshot):
    """Non-content evidence retained with an owner-reviewed rejection."""
    return {"result_sha256": snapshot["result_sha256"], "check_sha256": _digest(snapshot["check"]),
            "status": snapshot["status"]}


def pause_failed_check(store, ident, step_id, job_id, result_sha256):
    """Pause only the still-active exact failed check; never reject or dispatch."""
    import time

    with store._lock, store.db:
        store.db.execute("BEGIN IMMEDIATE")
        snapshot = failure_snapshot(store, ident, step_id, job_id)
        if snapshot["goal_state"] != "active" or snapshot["result_sha256"] != result_sha256:
            return None
        now = time.time()
        store.db.execute("UPDATE goals SET state='paused',updated=? WHERE id=? AND state='active'", (now, ident))
        store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'goal_automatic_check_paused',?,?)",
                         (ident, f"Milestone {snapshot['step_index'] + 1} content check did not match ({snapshot['status']}); owner review required", now))
    return store.get_goal(ident)


def corrective_draft(store, ident, step):
    """Draft from a reviewed check, without copying observed output into prompts."""
    snapshot = failure_snapshot(store, ident, step["id"], step["job_id"], rejected=True)
    review = step["review_rejections"][-1]
    if review.get("check_binding") != check_binding(snapshot):
        raise ValueError("The reviewed check or saved result changed; revise the criterion manually.")
    status = snapshot["status"]
    if snapshot["check"].get("kind") == "literal_text_v1":
        guidance = "Include the required literal exactly, preserving its case."
    elif status == "not_valid_json":
        guidance = "Return one valid JSON document without surrounding prose or duplicate keys."
    elif status == "path_missing":
        guidance = "Include the configured JSON path in the result and verify its value."
    else:
        guidance = "Verify the value at the configured JSON path against the stated criterion."
    return f"{snapshot['criterion'].strip()}\nAddress the reviewed check failure ({status}): {guidance}"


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


def pause_sensitive_check(store, ident, step_id, job_id, result_sha256):
    """Pause a matched check whose evidence cannot safely be retained."""
    import time
    from .store import _valid_goal_checkpoint_shape, _LEARNING_SECRET_MARKERS

    with store._lock, store.db:
        store.db.execute("BEGIN IMMEDIATE")
        row = store.db.execute("SELECT state,current_step,steps_json,acceptance_json FROM goals WHERE id=?", (ident,)).fetchone()
        if not row or row["state"] != "active":
            return None
        steps, criteria, index = json.loads(row["steps_json"]), json.loads(row["acceptance_json"]), row["current_step"]
        if not _valid_goal_checkpoint_shape(steps, criteria, index):
            return None
        step = steps[index]
        config = step.get("automatic_json_check")
        if (step.get("id") != step_id or step.get("job_id") != job_id or step.get("state") != "completed"
                or not isinstance(config, dict) or config.get("criterion_id") != step["criterion_ids"][0]):
            return None
        job = store.db.execute("SELECT state,parent_job_id,policy_json,result FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not job or job["state"] != "completed" or job["parent_job_id"] is not None or not isinstance(job["result"], str):
            return None
        policy = json.loads(job["policy_json"] or "{}")
        result = job["result"]
        if (not isinstance(policy, dict) or policy.get("goal_id") != ident or policy.get("goal_step_id") != step_id
                or hashlib.sha256(result.encode()).hexdigest() != result_sha256
                or not _LEARNING_SECRET_MARKERS.search(result[:500])
                or configured_goal_json_check(result, config) != "matched"):
            return None
        now = time.time()
        store.db.execute("UPDATE goals SET state='paused',updated=? WHERE id=? AND state='active'", (now, ident))
        store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'goal_sensitive_evidence_paused',?,?)",
                         (ident, f"Milestone {index + 1} evidence cannot be retained safely; owner review required", now))
    return store.get_goal(ident)
