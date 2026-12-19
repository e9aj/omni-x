"""Bounded, redacted reconciliation of settled Goal task trees for owner review."""
import hashlib
import json
import math
import re
from .usage_evidence import unreported_usage_tasks

MAX_TASKS = 128
MAX_USAGE_ROWS = 4096
_ID = re.compile(r"[0-9a-f-]{36}")


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def recovery_tree_snapshot(db, goal_id, step):
    """Bind review to saved task/usage metadata without returning task text or errors."""
    current = step.get("job_id")
    prior = step.get("prior_job_ids", [])
    if (not isinstance(current, str) or not _ID.fullmatch(current) or not isinstance(prior, list)
            or len(prior) > 2 or any(not isinstance(i, str) or not _ID.fullmatch(i) for i in prior)
            or len(set([current, *prior])) != 1 + len(prior)):
        raise ValueError("The saved goal task history is invalid.")
    roots = [current, *prior]
    rows = db.execute("""
        WITH RECURSIVE tree(id) AS (
            SELECT id FROM jobs WHERE id IN (SELECT value FROM json_each(?))
            UNION SELECT j.id FROM jobs j JOIN tree t ON j.parent_job_id=t.id
            LIMIT ?
        )
        SELECT j.id,j.parent_job_id,j.state,j.started,j.finished,j.updated,j.policy_json,j.result,j.error
        FROM jobs j JOIN tree t ON j.id=t.id ORDER BY j.id
    """, (json.dumps(roots), MAX_TASKS + 1)).fetchall()
    if len(rows) > MAX_TASKS:
        raise ValueError("The goal task tree exceeds the recovery review limit.")
    by_id = {r["id"]: r for r in rows}
    if any(root not in by_id or by_id[root]["parent_job_id"] is not None for root in roots):
        raise ValueError("The saved goal task history is incomplete.")
    for root in roots:
        try:
            policy = json.loads(by_id[root]["policy_json"] or "{}")
        except (ValueError, TypeError):
            policy = None
        if not isinstance(policy, dict) or policy.get("goal_id") != goal_id or policy.get("goal_step_id") != step["id"]:
            raise ValueError("The saved goal task binding is invalid.")
    for row in rows:
        if row["id"] not in roots and row["parent_job_id"] not in by_id:
            raise ValueError("The saved goal task tree is invalid.")
        if row["state"] in {"queued", "running"}:
            raise ValueError("specialist tasks must settle before recovery review")
        if row["state"] not in {"completed", "failed", "cancelled"}:
            raise ValueError("The saved goal task state is invalid.")
        if any(v is not None and (type(v) not in (int, float) or not math.isfinite(v) or v <= 0)
               for v in (row["started"], row["finished"], row["updated"])):
            raise ValueError("The saved goal task timing is invalid.")
        if any(v is not None and not isinstance(v, str) for v in (row["policy_json"], row["result"], row["error"])):
            raise ValueError("The saved goal task record is invalid.")
    usage = db.execute("""
        SELECT id,task_id,input_tokens,output_tokens FROM usage
        WHERE task_id IN (SELECT value FROM json_each(?)) ORDER BY id LIMIT ?
    """, (json.dumps(sorted(by_id)), MAX_USAGE_ROWS + 1)).fetchall()
    if len(usage) > MAX_USAGE_ROWS or any(type(r[k]) is not int or r[k] < 0
                                           for r in usage for k in ("input_tokens", "output_tokens")):
        raise ValueError("The saved goal usage history is invalid or exceeds the review limit.")
    # Text remains local and is bound only through the digest. No prompts, outputs,
    # provider identities, error text or credentials are returned in the review.
    records = [{**{k: r[k] for k in ("id", "parent_job_id", "state", "started", "finished", "updated")},
                "content_sha256": _digest([r["policy_json"], r["result"], r["error"]])} for r in rows]
    usage_records = [dict(r) for r in usage]
    incomplete = unreported_usage_tasks(db, by_id)
    return {
        "version": 1,
        "sha256": _digest([roots, records, usage_records, sorted(incomplete)]),
        "prior_attempts": len(prior),
        "specialist_tasks": len(rows) - len(roots),
        "completed": sum(r["state"] == "completed" for r in rows),
        "failed": sum(r["state"] == "failed" for r in rows),
        "cancelled": sum(r["state"] == "cancelled" for r in rows),
        "started": sum(r["started"] is not None for r in rows),
        "tasks_without_usage": len(rows) - len({r["task_id"] for r in usage} - incomplete),
        "usage_records": len(usage),
        "input_tokens": sum(r["input_tokens"] for r in usage),
        "output_tokens": sum(r["output_tokens"] for r in usage),
    }
