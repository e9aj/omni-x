"""Owner-reviewed allowance increases for paused, non-paid goals.

This changes only the existing admission counters' limits. It never resumes a
goal, resets usage, changes paid/tool policy or creates work.
"""
import hashlib
import json
import re
import time
from contextlib import contextmanager

from .store import _LEARNING_SECRET_MARKERS, _valid_goal_checkpoint_shape
from .worker_lock import WorkerLock


@contextmanager
def _quiescent_worker(service):
    # A different process may own the queue. Hold its OS lock when this
    # service is idle, and exclude local dispatch while inspecting the ledger.
    temporary = None
    if not service._worker_lock._held:
        temporary = WorkerLock(service.store.path)
        if not temporary.acquire():
            temporary.close()
            raise ValueError("Another worker owns the queue. Review the allowance on its host.")
    try:
        with service._inflight_lock, service._child_threads_lock:
            if service._child_threads:
                raise ValueError("Wait for specialist work to settle before reviewing an allowance.")
            yield
    finally:
        if temporary:
            temporary.close()


def _review_locked(service, goal_id, request_limit, token_limit, reason):
    if (not isinstance(goal_id, str) or not re.fullmatch(r"[0-9a-f-]{36}", goal_id)
            or type(request_limit) is not int or not 1 <= request_limit <= 100
            or type(token_limit) is not int or not 100 <= token_limit <= 10_000_000
            or not isinstance(reason, str) or not 20 <= len(reason.strip()) <= 500
            or "\x00" in reason or _LEARNING_SECRET_MARKERS.search(reason)):
        raise ValueError("Allowance limits or owner reason are invalid.")
    store = service.store
    goal = store.db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
    if not goal or goal["state"] != "paused" or goal["paid_authorized"]:
        raise ValueError("Only paused goals without paid authorisation can receive an allowance increase.")
    try:
        steps, criteria = json.loads(goal["steps_json"]), json.loads(goal["acceptance_json"])
    except (TypeError, ValueError):
        raise ValueError("The saved goal checkpoint is unreadable.") from None
    if not _valid_goal_checkpoint_shape(steps, criteria, goal["current_step"]):
        raise ValueError("The saved goal checkpoint is invalid.")
    roots = set()
    for step in steps:
        if step.get("job_id"):
            roots.add(step["job_id"])
        prior = step.get("prior_job_ids", [])
        if not isinstance(prior, list) or len(prior) > 3 or any(not isinstance(item, str) for item in prior):
            raise ValueError("The saved goal task history is invalid.")
        roots.update(prior)
    task_binding = []
    if roots:
        jobs = store.db.execute(
            "WITH RECURSIVE tree(id) AS (SELECT id FROM jobs WHERE id IN (SELECT value FROM json_each(?)) "
            "UNION SELECT jobs.id FROM jobs JOIN tree ON jobs.parent_job_id=tree.id LIMIT 129) "
            "SELECT jobs.id,jobs.state,jobs.updated,jobs.parent_job_id, "
            "CASE WHEN length(jobs.policy_json)<=1000000 THEN jobs.policy_json END AS policy_json, "
            "CASE WHEN length(jobs.result)<=1000000 THEN jobs.result END AS result, "
            "CASE WHEN length(jobs.error)<=1000000 THEN jobs.error END AS error, "
            "(coalesce(length(jobs.policy_json),0)>1000000 OR coalesce(length(jobs.result),0)>1000000 "
            "OR coalesce(length(jobs.error),0)>1000000) AS oversized "
            "FROM jobs JOIN tree ON jobs.id=tree.id ORDER BY jobs.id", (json.dumps(sorted(roots)),)).fetchall()
        if len(jobs) > 128:
            raise ValueError("The goal task tree exceeds the allowance review limit.")
        if any(job["oversized"] for job in jobs):
            raise ValueError("The goal task evidence exceeds the allowance review limit.")
        if not roots.issubset({job["id"] for job in jobs}):
            raise ValueError("The saved goal task history is incomplete.")
        if any(job["state"] not in {"completed", "failed", "cancelled"} or job["id"] in service._inflight for job in jobs):
            raise ValueError("Wait for the goal task tree to settle before reviewing an allowance.")
        task_binding = [{**{key: job[key] for key in ("id", "state", "updated", "parent_job_id")},
                         "content_sha256": hashlib.sha256(json.dumps(
                             [job["policy_json"], job["result"], job["error"]], ensure_ascii=False).encode()).hexdigest()}
                        for job in jobs]
    request = store.db.execute("SELECT limit_count,used FROM request_budgets WHERE id=?", (goal_id,)).fetchone()
    token = store.db.execute("SELECT limit_count,reserved,reported,unreported FROM token_budgets WHERE id=?", (goal_id,)).fetchone()
    if not request or not token or any(type(v) is not int or v < 0 for v in (*request, *token)):
        raise ValueError("The saved allowance is unavailable or invalid.")
    if (request_limit < request["limit_count"] or token_limit < token["limit_count"]
            or (request_limit == request["limit_count"] and token_limit == token["limit_count"])
            or request_limit <= request["used"] or token_limit <= token["reserved"]):
        raise ValueError("Increase at least one limit and leave both limits above their charged usage.")
    current = {"request": dict(request), "token": dict(token)}
    task_summary = {"total": len(task_binding), **{state: sum(job["state"] == state for job in task_binding)
                    for state in ("completed", "failed", "cancelled")}}
    review = {"goal_id": goal_id, "step_index": goal["current_step"], "step_id": steps[goal["current_step"]]["id"],
              "settled_tasks": task_summary,
              "current": current, "proposed": {"request_limit": request_limit, "token_limit": token_limit}, "reason": reason.strip()}
    binding = {"review": review, "goal": dict(goal), "tasks": task_binding}
    review["review_sha256"] = hashlib.sha256(json.dumps(binding, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return review


def goal_allowance_request(service, body):
    if not isinstance(body, dict) or body.get("action") not in {"preview", "save"}:
        raise ValueError("Invalid goal allowance request.")
    required = {"action", "goal_id", "request_limit", "token_limit", "reason"}
    if body["action"] == "save":
        required |= {"review_sha256", "confirmed"}
    if set(body) != required or body["action"] == "save" and body["confirmed"] is not True:
        raise ValueError("Explicit allowance review confirmation is required.")
    store = service.store
    with _quiescent_worker(service), store._lock:
        store.db.execute("BEGIN IMMEDIATE" if body["action"] == "save" else "BEGIN")
        try:
            review = _review_locked(service, body["goal_id"], body["request_limit"], body["token_limit"], body["reason"])
            if body["action"] == "save":
                if body["review_sha256"] != review["review_sha256"]:
                    raise ValueError("Goal checkpoint or usage changed. Preview the allowance again.")
                store.db.execute("UPDATE request_budgets SET limit_count=? WHERE id=?", (body["request_limit"], body["goal_id"]))
                store.db.execute("UPDATE token_budgets SET limit_count=? WHERE id=?", (body["token_limit"], body["goal_id"]))
                now = time.time()
                store.db.execute("UPDATE goals SET updated=? WHERE id=?", (now, body["goal_id"]))
                detail = (f"Owner increased unpaid allowance: requests {review['current']['request']['limit_count']} → {body['request_limit']}; "
                          f"tokens {review['current']['token']['limit_count']} → {body['token_limit']}. Reason: {review['reason']}")
                store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'goal_allowance_reviewed',?,?)",
                                 (body["goal_id"], detail, now))
            store.db.commit()
        except Exception:
            store.db.rollback()
            raise
    return review if body["action"] == "preview" else {"goal": store.get_goal(body["goal_id"])}
