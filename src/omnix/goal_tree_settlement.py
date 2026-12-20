"""Bounded reconciliation of a Goal result and its delegated job tree."""

import json
import time
import hashlib


def goal_tree_review(store, goal_id, step_id, job_id):
    """Read bounded task states for the exact Goal root, without task content."""
    unavailable = {"status": "unavailable", "tasks": [], "review_sha256": None}
    root = store.db.execute("SELECT state,parent_job_id,policy_json FROM jobs WHERE id=?", (job_id,)).fetchone()
    try:
        policy = json.loads(root["policy_json"] or "{}") if root else None
    except (ValueError, TypeError):
        return unavailable
    if (not root or root["state"] != "completed" or root["parent_job_id"] is not None
            or not isinstance(policy, dict) or policy.get("goal_id") != goal_id
            or policy.get("goal_step_id") != step_id):
        return unavailable
    # Delegation is limited to four levels. Bound breadth too, and require
    # owner review if the saved tree exceeds either limit or contains a cycle.
    rows = store.db.execute(
        "WITH RECURSIVE tree(id,depth) AS (SELECT id,0 FROM jobs WHERE id=? "
        "UNION SELECT j.id,t.depth+1 FROM jobs j JOIN tree t ON j.parent_job_id=t.id WHERE t.depth<4 LIMIT 130) "
        "SELECT t.id,t.depth,j.parent_job_id,j.state,j.updated,"
        "CASE WHEN length(j.policy_json)<=1000000 THEN j.policy_json ELSE NULL END AS policy_json,"
        "CASE WHEN length(j.result)<=1000000 THEN j.result ELSE NULL END AS result,"
        "CASE WHEN length(j.error)<=1000000 THEN j.error ELSE NULL END AS error,"
        "(coalesce(length(j.result),0)>1000000 OR coalesce(length(j.error),0)>1000000 "
        "OR coalesce(length(j.policy_json),0)>1000000) AS oversized,"
        "EXISTS(SELECT 1 FROM jobs c WHERE c.parent_job_id=t.id) AS has_child "
        "FROM tree t JOIN jobs j ON j.id=t.id", (job_id,)).fetchall()
    if len(rows) > 128 or any(row["depth"] == 4 and row["has_child"] for row in rows):
        return unavailable
    if any(row["oversized"] or row["state"] not in {"queued", "running", "completed", "failed", "cancelled"} for row in rows):
        return unavailable
    rows = sorted(rows, key=lambda row: (row["depth"], row["id"]))
    tasks = [{key: row[key] for key in ("id", "parent_job_id", "state", "depth")} for row in rows]
    bindings = [[*task.values(), row["updated"], hashlib.sha256(json.dumps(
        [row["policy_json"], row["result"], row["error"]], ensure_ascii=False).encode()).hexdigest()]
        for task, row in zip(tasks, rows)]
    digest = hashlib.sha256(json.dumps([goal_id, step_id, job_id, bindings], sort_keys=True,
                                        separators=(",", ":")).encode()).hexdigest()
    if any(row["state"] in {"queued", "running"} for row in rows):
        status = "pending"
    elif any(row["state"] in {"failed", "cancelled"} for row in rows):
        status = "failed"
    else:
        status = "settled"
    return {"status": status, "tasks": tasks, "review_sha256": digest}


def goal_tree_status(store, goal_id, step_id, job_id):
    """Check ownership and terminal states. Call while holding the store lock."""
    return goal_tree_review(store, goal_id, step_id, job_id)["status"]


def prepare_goal_tree(store, goal_id, step_id, job_id):
    """Pause a failed or unreviewable tree without changing its jobs or budget."""
    with store._lock, store.db:
        store.db.execute("BEGIN IMMEDIATE")
        row = store.db.execute("SELECT state,current_step,steps_json FROM goals WHERE id=?", (goal_id,)).fetchone()
        if not row or row["state"] != "active":
            return "unavailable"
        steps = json.loads(row["steps_json"])
        index = row["current_step"]
        if type(index) is not int or not 0 <= index < len(steps):
            return "unavailable"
        step = steps[index]
        if (step.get("id") != step_id or step.get("job_id") != job_id or step.get("state") != "completed"
                or not isinstance(step.get("automatic_json_check"), dict)):
            return "unavailable"
        status = goal_tree_status(store, goal_id, step_id, job_id)
        if status in {"failed", "unavailable"}:
            step["automatic_tree_review"] = status
            now = time.time()
            store.db.execute("UPDATE goals SET state='paused',steps_json=?,updated=? WHERE id=? AND state='active'",
                             (json.dumps(steps, ensure_ascii=False), now, goal_id))
            store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'goal_tree_review_required',?,?)",
                             (goal_id, f"Milestone {index + 1} specialist tree requires owner review ({status}); no continuation started", now))
        return status


def goal_for_settled_descendant(store, job_id):
    """Find only the exact active Goal root of a settled descendant."""
    with store._lock:
        current, seen = job_id, set()
        for _ in range(5):
            if current in seen:
                return None
            seen.add(current)
            job = store.db.execute("SELECT id,state,parent_job_id,policy_json FROM jobs WHERE id=?", (current,)).fetchone()
            if not job or job["state"] not in {"completed", "failed", "cancelled"}:
                return None
            if job["parent_job_id"]:
                current = job["parent_job_id"]
                continue
            if current == job_id or job["state"] != "completed":
                return None
            try:
                policy = json.loads(job["policy_json"] or "{}")
                goal_id, step_id = policy.get("goal_id"), policy.get("goal_step_id")
            except (ValueError, TypeError, AttributeError):
                return None
            if not isinstance(goal_id, str) or not isinstance(step_id, str):
                return None
            goal = store.get_goal(goal_id)
            if not goal or goal["state"] != "active" or not 0 <= goal["current_step"] < len(goal["steps"]):
                return None
            step = goal["steps"][goal["current_step"]]
            if step.get("id") == step_id and step.get("job_id") == current and isinstance(step.get("automatic_json_check"), dict):
                return goal_id, current
            return None
    return None


def pause_failed_goal_reconciliation(store, goal_id, root_id):
    """Pause only the still-bound automatic milestone after reconciliation fails.

    Never alter jobs, evidence or a cursor already advanced by another worker.
    """
    with store._lock, store.db:
        store.db.execute("BEGIN IMMEDIATE")
        row = store.db.execute("SELECT state,current_step,steps_json FROM goals WHERE id=?", (goal_id,)).fetchone()
        root = store.db.execute("SELECT state,parent_job_id,policy_json FROM jobs WHERE id=?", (root_id,)).fetchone()
        if not row or row["state"] != "active" or not root or root["state"] != "completed" or root["parent_job_id"] is not None:
            return False
        try:
            steps = json.loads(row["steps_json"])
            policy = json.loads(root["policy_json"] or "{}")
            index = row["current_step"]
            if type(index) is not int or not isinstance(steps, list) or not 0 <= index < len(steps):
                return False
            step = steps[index]
            if (not isinstance(step, dict) or not isinstance(policy, dict) or policy.get("goal_id") != goal_id
                    or policy.get("goal_step_id") != step.get("id") or step.get("job_id") != root_id
                    or step.get("state") not in {"running", "completed"} or not isinstance(step.get("automatic_json_check"), dict)):
                return False
        except (TypeError, ValueError):
            return False
        now = time.time()
        store.db.execute("UPDATE goals SET state='paused',updated=? WHERE id=? AND state='active'", (now, goal_id))
        store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'goal_continuation_blocked',?,?)",
                         (goal_id, f"Milestone {index + 1} specialist reconciliation failed; review saved evidence before resuming", now))
        return True
