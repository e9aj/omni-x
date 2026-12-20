"""Owner-reviewed dependency edges for untouched Goal milestones."""
import hashlib
import json
import re
import time

from .store import _LEARNING_SECRET_MARKERS, _valid_goal_checkpoint_shape


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def goal_dependency_add(store, goal_id, body):
    keys = {"action", "source_step_id", "target_step_id", "reason"}
    valid_id = lambda value: isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f-]{36}", value))
    if (not valid_id(goal_id) or not isinstance(body, dict) or not isinstance(body.get("action"), str)
            or body["action"] not in {"preview", "save"}):
        raise ValueError("Invalid dependency review request.")
    save = body["action"] == "save"
    if save:
        keys |= {"review_sha256", "confirmed"}
    if (set(body) != keys or not valid_id(body["source_step_id"]) or not valid_id(body["target_step_id"])
            or not isinstance(body["reason"], str) or not 20 <= len(body["reason"].strip()) <= 500
            or "\x00" in body["reason"] or _LEARNING_SECRET_MARKERS.search(body["reason"])
            or save and (body["confirmed"] is not True or not isinstance(body["review_sha256"], str)
                         or not re.fullmatch(r"[0-9a-f]{64}", body["review_sha256"]))):
        raise ValueError("Invalid dependency review fields.")
    with store._lock:
        db = store.db
        db.execute("BEGIN IMMEDIATE" if save else "BEGIN")
        try:
            row = db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
            if not row or row["state"] not in {"draft", "paused"}:
                raise ValueError("Pause the goal before reviewing a dependency.")
            steps, criteria = json.loads(row["steps_json"]), json.loads(row["acceptance_json"])
            cursor = row["current_step"]
            if not _valid_goal_checkpoint_shape(steps, criteria, cursor):
                raise ValueError("The saved goal checkpoint is invalid.")
            if row["state"] == "draft":
                budgets = db.execute(
                    "SELECT r.used,t.reserved FROM request_budgets r JOIN token_budgets t ON t.id=r.id WHERE r.id=?",
                    (goal_id,)).fetchone()
                if (cursor != 0 or not budgets or budgets["used"] or budgets["reserved"] or any(
                        step["state"] != "pending" or step.get("job_id") is not None or step["attempts"] != 0
                        or any(step.get(key) for key in ("evidence", "accepted_at", "prior_job_ids", "_start_intent", "_retry_restore"))
                        for step in steps)):
                    raise ValueError("Only an untouched draft can receive dependencies.")
            ids = [step["id"] for step in steps]
            source, target = body["source_step_id"], body["target_step_id"]
            if source not in ids or target not in ids or not ids.index(source) < ids.index(target) or ids.index(target) <= cursor:
                raise ValueError("The prerequisite must precede an untouched future milestone.")
            source_index, target_index = ids.index(source), ids.index(target)
            step = steps[target_index]
            if (step["state"] != "pending" or step.get("job_id") is not None or step["attempts"] != 0
                    or any(step.get(k) for k in ("evidence", "accepted_at", "prior_job_ids", "recovery_review",
                                                 "replan_count", "_start_intent", "_retry_restore", "result_binding"))):
                raise ValueError("Only untouched future milestones can gain dependencies.")
            dependencies = step.get("depends_on", [])
            if source in dependencies or len(dependencies) >= 9:
                raise ValueError("This dependency already exists or the limit was reached.")
            if source_index < cursor and store.goal_evidence_bindings(goal_id)[source_index]["status"] != "current":
                raise ValueError("The earlier prerequisite evidence must be current.")
            if steps[source_index]["state"] == "rejected":
                raise ValueError("Revise the rejected prerequisite before linking it.")
            roots = [s["job_id"] for s in steps if s.get("job_id")]
            active = db.execute("""WITH RECURSIVE tree(id) AS (
                SELECT id FROM jobs WHERE id IN (SELECT value FROM json_each(?))
                UNION SELECT j.id FROM jobs j JOIN tree t ON j.parent_job_id=t.id)
                SELECT 1 FROM jobs JOIN tree ON jobs.id=tree.id WHERE jobs.state IN ('queued','running') LIMIT 1""",
                (json.dumps(roots),)).fetchone()
            if active:
                raise ValueError("Wait for the goal task tree to settle before changing dependencies.")
            proposed = [*dependencies, source]
            step["depends_on"] = proposed
            if not _valid_goal_checkpoint_shape(steps, criteria, cursor):
                raise ValueError("The dependency would invalidate the goal plan.")
            # Bind the full saved checkpoint before the prospective edit, plus the exact owner reason.
            review = {"goal_id": goal_id, "source_step_id": source, "target_step_id": target,
                      "reason": body["reason"].strip(), "dependencies": proposed}
            review["review_sha256"] = _digest([dict(row), review])
            if save:
                if body["review_sha256"] != review["review_sha256"]:
                    raise ValueError("The goal checkpoint changed. Preview the dependency again.")
                history = step.get("dependency_add_reviews", [])
                if not isinstance(history, list) or len(history) >= 20:
                    raise ValueError("The dependency review history is full or invalid.")
                now = time.time()
                step["dependency_add_reviews"] = history + [{"source_step_id": source, "reason": review["reason"],
                    "review_sha256": review["review_sha256"], "reviewed_at": now}]
                db.execute("UPDATE goals SET steps_json=?,updated=? WHERE id=?",
                           (json.dumps(steps, ensure_ascii=False), now, goal_id))
                db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'goal_dependency_added',?,?)",
                           (goal_id, f"Owner linked {source} before {target}; review {review['review_sha256']}; no work dispatched", now))
            db.commit()
        except Exception:
            db.rollback()
            raise
    return {"goal": store.get_goal(goal_id), "task_id": None, "continued": False} if save else {"review": review}
