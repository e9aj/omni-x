"""Recheck durable Goal ownership before each provider or tool action.

The dispatch window limits new job claims. It does not terminate an already
running job when the window expires; explicit pause/cancel still revokes it.
"""
from __future__ import annotations

import json


def require_live_goal_job(store, job_id: str) -> None:
    """Fail closed on a stopped, superseded or malformed running job tree.

    Non-Goal budgeted trees retain their existing policy. A single read
    transaction gives all ancestors one snapshot.
    """
    with store._lock, store.db:
        db = store.db
        db.execute("BEGIN")
        current, seen = job_id, set()
        root = None
        all_running = True
        for _ in range(5):  # root plus the four supported delegation levels
            if not isinstance(current, str) or current in seen:
                raise RuntimeError("Goal task ownership is unavailable; no action dispatched")
            seen.add(current)
            row = db.execute("SELECT id,state,parent_job_id,policy_json FROM jobs WHERE id=?", (current,)).fetchone()
            if not row:
                raise RuntimeError("Goal task ownership is unavailable; no action dispatched")
            all_running = all_running and row["state"] == "running"
            root = row
            if row["parent_job_id"] is None:
                break
            current = row["parent_job_id"]
        else:
            raise RuntimeError("Goal task ownership is unavailable; no action dispatched")
        try:
            policy = json.loads(root["policy_json"] or "{}")
        except (TypeError, ValueError):
            raise RuntimeError("Goal task ownership is unavailable; no action dispatched") from None
        if not isinstance(policy, dict):
            raise RuntimeError("Goal task ownership is unavailable; no action dispatched")
        goal_id, step_id = policy.get("goal_id"), policy.get("goal_step_id")
        if goal_id is None and step_id is None:
            # An incomplete Goal binding must not be treated as an ordinary
            # swarm just because both root claim fields were removed.
            budget = policy.get("request_budget_id")
            if isinstance(budget, str) and db.execute("SELECT 1 FROM goals WHERE id=?", (budget,)).fetchone():
                raise RuntimeError("Goal task ownership is unavailable; no action dispatched")
            return
        if not all_running:
            raise RuntimeError("Goal task stopped or changed; no action dispatched")
        if not isinstance(goal_id, str) or not isinstance(step_id, str) or policy.get("request_budget_id") != goal_id:
            raise RuntimeError("Goal task ownership is unavailable; no action dispatched")
        goal = db.execute("SELECT state,current_step,steps_json FROM goals WHERE id=?", (goal_id,)).fetchone()
        try:
            steps = json.loads(goal["steps_json"]) if goal else None
            index = goal["current_step"] if goal else None
            valid = (goal and goal["state"] == "active" and type(index) is int and isinstance(steps, list)
                     and 0 <= index < len(steps) and isinstance(steps[index], dict)
                     and steps[index].get("id") == step_id and steps[index].get("job_id") == root["id"]
                     and steps[index].get("state") == "running")
        except (TypeError, ValueError):
            valid = False
        if not valid:
            raise RuntimeError("Goal task stopped or changed; no action dispatched")
