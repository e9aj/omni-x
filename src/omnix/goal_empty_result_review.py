"""Owner review of a completed Goal task with no usable text result."""

import hashlib
import json
import re
import time

from .goal_allowance_review import _quiescent_worker
from .goal_tree_settlement import goal_tree_review
from .store import _valid_goal_checkpoint_shape


def empty_result_review(service, goal_id, action, index, step_id, job_id, review_sha256=None):
    valid_id = lambda value: isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f-]{36}", value))
    if (action not in {"preview_empty_result", "reject_empty_result"} or not all(map(valid_id, (goal_id, step_id, job_id)))
            or type(index) is not int or not 0 <= index < 10
            or action == "reject_empty_result" and (not isinstance(review_sha256, str)
                or not re.fullmatch(r"[0-9a-f]{64}", review_sha256))):
        raise ValueError("Invalid empty-result review request.")
    store = service.store
    with _quiescent_worker(service), store._lock:
        db = store.db
        db.execute("BEGIN IMMEDIATE" if action == "reject_empty_result" else "BEGIN")
        try:
            row = db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
            if not row or row["state"] not in {"active", "paused"} or row["current_step"] != index:
                raise ValueError("The current goal milestone changed.")
            steps, criteria = json.loads(row["steps_json"]), json.loads(row["acceptance_json"])
            if not _valid_goal_checkpoint_shape(steps, criteria, index):
                raise ValueError("The goal checkpoint is invalid.")
            step = steps[index]
            job = db.execute("SELECT state,result,policy_json,parent_job_id FROM jobs WHERE id=?", (job_id,)).fetchone()
            if (step["id"] != step_id or step.get("job_id") != job_id or step["state"] != "completed"
                    or step.get("accepted_at") or step.get("evidence") or not job or job["state"] != "completed"
                    or job["parent_job_id"] is not None or job["result"] is not None and
                    (not isinstance(job["result"], str) or len(job["result"]) > 100_000 or job["result"].strip())):
                raise ValueError("The exact completed milestone does not have an empty result.")
            tree = goal_tree_review(store, goal_id, step_id, job_id)
            if (tree["status"] not in {"settled", "failed"}
                    or any(item["id"] in service._inflight for item in tree["tasks"])):
                raise ValueError("Wait for the complete milestone task tree to settle.")
            history = step.get("review_rejections", [])
            if not isinstance(history, list) or len(history) > 3:
                raise ValueError("The milestone rejection history is invalid.")
            result_hash = hashlib.sha256(json.dumps(job["result"], ensure_ascii=False).encode()).hexdigest()
            review = {"goal_id": goal_id, "step_id": step_id, "job_id": job_id, "step_index": index,
                      "goal_state": row["state"], "tree_status": tree["status"], "result_sha256": result_hash}
            review["review_sha256"] = hashlib.sha256(json.dumps([dict(row), review, tree["review_sha256"]],
                sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
            if action == "reject_empty_result":
                if review_sha256 != review["review_sha256"]:
                    raise ValueError("The empty-result review changed. Preview it again.")
                now = time.time()
                step["review_rejections"] = [*history, {"job_id": job_id, "at": now,
                    "reason": "Owner reviewed the completed task and found no usable result text.",
                    "empty_result_review_sha256": review_sha256, "empty_result_sha256": result_hash}]
                step["state"] = "rejected"
                db.execute("UPDATE goals SET state='paused',steps_json=?,updated=? WHERE id=?",
                           (json.dumps(steps, ensure_ascii=False), now, goal_id))
                db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'goal_empty_result_reviewed',?,?)",
                           (goal_id, f"Owner rejected empty result for milestone {index + 1}; no work started", now))
            db.commit()
        except Exception:
            db.rollback()
            raise
    return {"review": review} if action == "preview_empty_result" else {"goal": store.get_goal(goal_id), "task_id": None, "continued": False}
