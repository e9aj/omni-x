"""Explicit renewal of an expired, paused Goal dispatch window.

Renewal never resumes work, changes permissions, or resets usage. The new
wall-clock window starts on save, including time spent paused.
"""
import hashlib
import json
import math
import re
import time

from .goal_dispatch_window import dispatch_window
from .goal_plan_fence import goal_dependency_edit_fence
from .store import _LEARNING_SECRET_MARKERS, _valid_goal_checkpoint_shape

MAX_RENEWALS = 5


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _review(service, body, now):
    store = service.store
    row = store.db.execute("SELECT * FROM goals WHERE id=?", (body["goal_id"],)).fetchone()
    if not row or row["state"] != "paused" or row["paid_authorized"]:
        raise ValueError("Only paused goals without paid authorisation can renew a dispatch window.")
    try:
        steps, criteria = json.loads(row["steps_json"]), json.loads(row["acceptance_json"])
    except (TypeError, ValueError):
        raise ValueError("The goal checkpoint is unreadable.") from None
    if not _valid_goal_checkpoint_shape(steps, criteria, row["current_step"]):
        raise ValueError("The goal checkpoint is invalid.")
    window = dispatch_window(steps)
    if (not window or window["started_at"] is None or not math.isfinite(now)
            or now < window["started_at"] + window["seconds"]):
        raise ValueError("Only an expired dispatch window can be renewed.")
    history = steps[0].get("dispatch_window_history", [])
    if (not isinstance(history, list) or len(history) >= MAX_RENEWALS or any(
            not isinstance(item, dict) or set(item) != {"seconds", "started_at", "renewed_at"}
            or type(item["seconds"]) is not int or not 60 <= item["seconds"] <= 86400
            or any(type(item[k]) not in (int, float) or not math.isfinite(item[k]) or item[k] <= 0
                   for k in ("started_at", "renewed_at"))
            or item["renewed_at"] < item["started_at"] + item["seconds"] for item in history)):
        raise ValueError("The dispatch window history is invalid or its renewal limit is reached.")
    if history and (any(history[i]["renewed_at"] != history[i + 1]["started_at"] for i in range(len(history) - 1))
                    or history[-1]["renewed_at"] != window["started_at"]):
        raise ValueError("The dispatch window history is inconsistent.")
    request = store.db.execute("SELECT limit_count,used FROM request_budgets WHERE id=?", (body["goal_id"],)).fetchone()
    token = store.db.execute("SELECT limit_count,reserved,reported,unreported FROM token_budgets WHERE id=?", (body["goal_id"],)).fetchone()
    if (not request or not token or any(type(v) is not int or v < 0 for v in (*request, *token))
            or request["used"] >= request["limit_count"] or token["reserved"] >= token["limit_count"]):
        raise ValueError("Review the existing allowance before renewing this window.")
    from .goal_recovery_tree import recovery_tree_snapshot
    jobs = []
    for step in steps:
        prior = step.get("prior_job_ids", [])
        if step.get("job_id") or prior:
            # The recovery snapshot binds task contents and usage through hashes.
            # A reset step can have prior attempts but no current job yet.
            bound = step if step.get("job_id") else {**step, "job_id": prior[-1], "prior_job_ids": prior[:-1]}
            jobs.append([step["id"], recovery_tree_snapshot(store.db, body["goal_id"], bound)["sha256"]])
    review = {"goal_id": body["goal_id"], "step_index": row["current_step"], "current": dict(window),
              "seconds": body["seconds"], "reason": body["reason"].strip(), "renewals": len(history),
              "request_budget": dict(request), "token_budget": dict(token)}
    review["review_sha256"] = _digest({"review": review, "goal": dict(row), "jobs": jobs})
    return review, steps, history


def goal_window_renewal_request(service, body):
    if not isinstance(body, dict) or body.get("action") not in ("preview", "save"):
        raise ValueError("Invalid dispatch renewal request.")
    fields = {"action", "goal_id", "seconds", "reason"}
    if body["action"] == "save":
        fields |= {"review_sha256", "confirmed"}
    if (set(body) != fields or not isinstance(body["goal_id"], str)
            or not re.fullmatch(r"[0-9a-f-]{36}", body["goal_id"])
            or type(body["seconds"]) is not int or not 60 <= body["seconds"] <= 86400
            or not isinstance(body["reason"], str) or not 20 <= len(body["reason"].strip()) <= 500
            or any(ord(c) < 32 for c in body["reason"]) or _LEARNING_SECRET_MARKERS.search(body["reason"])
            or body["action"] == "save" and (body["confirmed"] is not True
                or not isinstance(body["review_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", body["review_sha256"]))):
        raise ValueError("Invalid or unconfirmed dispatch renewal.")
    store = service.store
    # Exclude live dispatch and check the entire saved task tree before editing.
    with goal_dependency_edit_fence(service, body["goal_id"]):
        store.db.execute("BEGIN IMMEDIATE" if body["action"] == "save" else "BEGIN")
        try:
            now = time.time()
            review, steps, history = _review(service, body, now)
            if body["action"] == "save":
                if body["review_sha256"] != review["review_sha256"]:
                    raise ValueError("Goal checkpoint or usage changed; preview the renewal again.")
                old = steps[0]["dispatch_window"]
                steps[0]["dispatch_window_history"] = [*history, {**old, "renewed_at": now}]
                steps[0]["dispatch_window"] = {"seconds": body["seconds"], "started_at": now}
                store.db.execute("UPDATE goals SET steps_json=?,updated=? WHERE id=? AND state='paused'",
                                 (json.dumps(steps, ensure_ascii=False), now, body["goal_id"]))
                store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'goal_window_renewed',?,?)",
                    (body["goal_id"], f"Owner renewed dispatch window to {body['seconds']} seconds. Reason: {review['reason']}", now))
            store.db.commit()
        except Exception:
            store.db.rollback()
            raise
    return review if body["action"] == "preview" else {"goal": store.get_goal(body["goal_id"])}
