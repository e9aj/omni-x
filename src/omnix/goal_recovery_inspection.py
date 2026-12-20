"""Read-only local inspection of a failed Goal's exact saved task tree."""
import hashlib
import json
import re

from .goal_allowance_review import _quiescent_worker
from .goal_recovery_tree import MAX_TASKS
from .store import _LEARNING_SECRET_MARKERS

PAGE_SIZE = 4000
MAX_FIELD = 100_000
FIELDS = ("prompt", "result", "error")


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def goal_recovery_inspection(service, body):
    if isinstance(body, dict) and body.get("kind") == "milestone_tree":
        from .goal_specialist_inspection import inspect_goal_specialists
        return inspect_goal_specialists(service.store, body)
    if not isinstance(body, dict) or body.get("action") not in ("list", "page"):
        raise ValueError("Invalid recovery inspection request.")
    required = {"action", "goal_id", "proposal_sha256"}
    if body["action"] == "page":
        required |= {"inspection_sha256", "task_id", "field", "offset"}
    valid_id = lambda x: isinstance(x, str) and bool(re.fullmatch(r"[0-9a-f-]{36}", x))
    digest = lambda x: isinstance(x, str) and bool(re.fullmatch(r"[0-9a-f]{64}", x))
    if (set(body) != required or not valid_id(body.get("goal_id")) or not digest(body.get("proposal_sha256"))
            or body["action"] == "page" and (
                not digest(body.get("inspection_sha256")) or not valid_id(body.get("task_id"))
                or body.get("field") not in FIELDS or type(body.get("offset")) is not int
                or not 0 <= body["offset"] < MAX_FIELD or body["offset"] % PAGE_SIZE != 0)):
        raise ValueError("Invalid recovery inspection fields.")
    store = service.store
    with _quiescent_worker(service), store._lock:
        db = store.db
        db.execute("BEGIN")
        try:
            goal = store.get_goal(body["goal_id"])
            if not goal or type(goal["current_step"]) is not int:
                raise ValueError("The recovery checkpoint is unavailable.")
            index = goal["current_step"]
            proposal = store.goal_recovery_proposal(body["goal_id"], index)
            if proposal["proposal_sha256"] != body["proposal_sha256"]:
                raise ValueError("The recovery checkpoint changed. Review it again.")
            step = goal["steps"][index]
            roots = [step["job_id"], *step.get("prior_job_ids", [])]
            rows = db.execute("""
                WITH RECURSIVE tree(id) AS (
                    SELECT id FROM jobs WHERE id IN (SELECT value FROM json_each(?))
                    UNION SELECT j.id FROM jobs j JOIN tree t ON j.parent_job_id=t.id LIMIT ?
                )
                SELECT j.id,j.parent_job_id,j.state,
                    CASE WHEN length(j.prompt)<=? THEN j.prompt END AS prompt,
                    CASE WHEN length(j.result)<=? THEN j.result END AS result,
                    CASE WHEN length(j.error)<=? THEN j.error END AS error,
                    length(j.prompt) AS prompt_length,length(j.result) AS result_length,length(j.error) AS error_length
                FROM jobs j JOIN tree t ON j.id=t.id ORDER BY j.created,j.id
            """, (json.dumps(roots), MAX_TASKS + 1, MAX_FIELD, MAX_FIELD, MAX_FIELD)).fetchall()
            if (not rows or len(rows) > MAX_TASKS or not set(roots).issubset({r["id"] for r in rows})
                    or any(r["state"] not in {"completed", "failed", "cancelled"}
                           or r["id"] in service._inflight for r in rows)):
                raise ValueError("Wait for the complete task tree to settle.")
            metadata = []
            contents = {}
            bindings = []
            for row in rows:
                if not valid_id(row["id"]) or row["parent_job_id"] is not None and not valid_id(row["parent_job_id"]):
                    raise ValueError("The saved task tree is invalid.")
                fields = {}
                for field in FIELDS:
                    value, length = row[field], row[field + "_length"]
                    if length is None or length == 0:
                        state = "empty"
                    elif not isinstance(value, str) or "\x00" in value or _LEARNING_SECRET_MARKERS.search(value):
                        state = "withheld"
                    else:
                        state = "available"
                        contents[(row["id"], field)] = value
                    fields[field] = state
                    bindings.append([row["id"], field, length, _digest(value) if value is not None else None])
                metadata.append({"id": row["id"], "parent_id": row["parent_job_id"], "state": row["state"], "fields": fields})
            signature = _digest([body["goal_id"], body["proposal_sha256"], metadata, bindings])
            response = {"goal_id": body["goal_id"], "proposal_sha256": body["proposal_sha256"],
                        "inspection_sha256": signature}
            if body["action"] == "list":
                response["tasks"] = metadata
            else:
                if body["inspection_sha256"] != signature or (body["task_id"], body["field"]) not in contents:
                    raise ValueError("The saved task inspection changed or the field is unavailable.")
                text = contents[(body["task_id"], body["field"])]
                offset = body["offset"]
                if offset >= len(text):
                    raise ValueError("The requested task page is unavailable.")
                page = text[offset:offset + PAGE_SIZE]
                response.update(task_id=body["task_id"], field=body["field"], offset=offset, text=page,
                                next_offset=offset + len(page) if offset + len(page) < len(text) else None)
            db.commit()
            return response
        except Exception:
            db.rollback()
            raise
