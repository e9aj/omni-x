"""Fence Goal recovery against workers still unwinding a cancelled task."""
import re
from contextlib import contextmanager

from .goal_allowance_review import _quiescent_worker
from .goal_recovery_tree import MAX_TASKS


@contextmanager
def goal_recovery_worker(service, goal_id, job_id):
    """Keep queue ownership and local dispatch stable while reviewing/resetting.

    A terminal SQLite state can precede the worker's actual return. Delegated
    helper threads are covered by the worker fence, including direct child runs.
    """
    if not isinstance(job_id, str) or not re.fullmatch(r"[0-9a-f-]{36}", job_id):
        raise ValueError("The goal recovery task is invalid.")
    with _quiescent_worker(service), service.store._lock:
        goal = service.store.get_goal(goal_id)
        if (not goal or type(goal["current_step"]) is not int
                or not 0 <= goal["current_step"] < len(goal["steps"])
                or goal["steps"][goal["current_step"]].get("job_id") != job_id):
            raise ValueError("The goal recovery checkpoint changed. Reload it again.")
        rows = service.store.db.execute("""
            WITH RECURSIVE tree(id) AS (
                SELECT id FROM jobs WHERE id=? UNION
                SELECT j.id FROM jobs j JOIN tree t ON j.parent_job_id=t.id LIMIT ?
            ) SELECT id FROM tree
        """, (job_id, MAX_TASKS + 1)).fetchall()
        if not rows or len(rows) > MAX_TASKS:
            raise ValueError("The goal recovery task tree is unavailable or exceeds the review limit.")
        if any(row["id"] in service._inflight for row in rows):
            raise ValueError("Wait for the goal worker to stop before reviewing or retrying.")
        yield
