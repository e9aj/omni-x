"""Fence draft or paused Goal dependency edits against live worker ownership."""
from contextlib import contextmanager
import json
import re

from .goal_allowance_review import _quiescent_worker
from .goal_recovery_tree import MAX_TASKS


@contextmanager
def goal_dependency_edit_fence(service, goal_id):
    """Hold dispatch and activation stable while reviewing a paused plan.

    A terminal database row can precede the worker's actual return. Check the
    entire saved tree against both durable state and the live worker registry.
    """
    if not isinstance(goal_id, str) or not re.fullmatch(r"[0-9a-f-]{36}", goal_id):
        raise ValueError("The goal identifier is invalid.")
    with service._goal_activation_lock, _quiescent_worker(service), service.store._lock:
        db = service.store.db
        row = db.execute("SELECT state,steps_json FROM goals WHERE id=?", (goal_id,)).fetchone()
        if not row or row["state"] not in {"draft", "paused"}:
            raise ValueError("Pause the goal before reviewing dependencies.")
        try:
            steps = json.loads(row["steps_json"])
            if not isinstance(steps, list) or not 1 <= len(steps) <= 10:
                raise ValueError
            roots = []
            for step in steps:
                prior = step.get("prior_job_ids", [])
                if not isinstance(prior, list) or len(prior) > 3:
                    raise ValueError
                roots.extend(prior)
                if step.get("job_id") is not None:
                    roots.append(step["job_id"])
            if (any(not isinstance(root, str) or not re.fullmatch(r"[0-9a-f-]{36}", root) for root in roots)
                    or len(set(roots)) != len(roots)):
                raise ValueError
            if row["state"] == "draft" and (roots or any(
                    step.get("state") != "pending" or step.get("attempts") != 0
                    or any(step.get(key) for key in ("evidence", "accepted_at", "_start_intent", "_retry_restore"))
                    for step in steps)):
                raise ValueError
        except (AttributeError, TypeError, ValueError):
            raise ValueError("The saved goal task history is invalid.") from None
        if roots:
            jobs = db.execute("""WITH RECURSIVE tree(id) AS (
                SELECT id FROM jobs WHERE id IN (SELECT value FROM json_each(?))
                UNION SELECT j.id FROM jobs j JOIN tree t ON j.parent_job_id=t.id LIMIT ?
            ) SELECT j.id,j.parent_job_id,j.state,j.policy_json FROM jobs j JOIN tree t ON j.id=t.id""",
                (json.dumps(roots), MAX_TASKS + 1)).fetchall()
            by_id = {job["id"]: job for job in jobs}
            if len(jobs) > MAX_TASKS or not set(roots).issubset(by_id):
                raise ValueError("The saved goal task tree is incomplete or exceeds the review limit.")
            for root in roots:
                job = by_id[root]
                try:
                    policy = json.loads(job["policy_json"] or "{}")
                except (TypeError, ValueError):
                    policy = None
                if job["parent_job_id"] is not None or not isinstance(policy, dict) or policy.get("goal_id") != goal_id:
                    raise ValueError("The saved goal task binding is invalid.")
            if any(job["state"] not in {"completed", "failed", "cancelled"}
                   or job["id"] in service._inflight for job in jobs):
                raise ValueError("Wait for the complete goal task tree to settle before changing dependencies.")
        yield
