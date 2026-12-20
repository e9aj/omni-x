"""Read-only inspection of failed specialist records for an exact Goal milestone."""
import hashlib
import json
import re
import unicodedata

from .goal_tree_settlement import goal_tree_review
from .store import _LEARNING_SECRET_MARKERS, _valid_goal_checkpoint_shape

_FIELDS = ("prompt", "result", "error")
_MAX_FIELD = 100_000
_PAGE = 4000


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def inspect_goal_specialists(store, body):
    valid_id = lambda value: isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f-]{36}", value))
    valid_hash = lambda value: isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f]{64}", value))
    if not isinstance(body, dict) or body.get("action") not in ("list", "page"):
        raise ValueError("Invalid milestone specialist inspection.")
    keys = {"kind", "action", "goal_id", "step_id", "job_id", "proposal_sha256"}
    if body["action"] == "page":
        keys |= {"inspection_sha256", "task_id", "field", "offset"}
    if (set(body) != keys or body["kind"] != "milestone_tree"
            or not all(valid_id(body.get(key)) for key in ("goal_id", "step_id", "job_id"))
            or not valid_hash(body.get("proposal_sha256"))
            or body["action"] == "page" and (not valid_hash(body.get("inspection_sha256"))
                or not valid_id(body.get("task_id")) or body.get("field") not in _FIELDS
                or type(body.get("offset")) is not int or not 0 <= body["offset"] < _MAX_FIELD
                or body["offset"] % _PAGE)):
        raise ValueError("Invalid milestone specialist inspection fields.")
    with store._lock:
        db = store.db
        db.execute("BEGIN")
        try:
            goal = store.get_goal(body["goal_id"])
            if (not goal or goal["state"] not in {"active", "paused"}
                    or not _valid_goal_checkpoint_shape(goal["steps"], goal["acceptance_criteria"], goal["current_step"])):
                raise ValueError("The milestone checkpoint is unavailable.")
            index = next((i for i, item in enumerate(goal["steps"]) if item["id"] == body["step_id"]), None)
            if index is None:
                raise ValueError("The milestone checkpoint changed.")
            step = goal["steps"][index]
            current = index == goal["current_step"] and step["state"] == "completed" and goal["state"] in {"active", "paused"}
            historical = (index <= goal["current_step"] and step["state"] == "accepted"
                          and goal["state"] in {"paused", "completed"}
                          and isinstance(step.get("result_binding"), dict))
            if step.get("job_id") != body["job_id"] or not (current or historical):
                raise ValueError("The milestone checkpoint changed.")
            tree = goal_tree_review(store, body["goal_id"], body["step_id"], body["job_id"])
            if tree["status"] != "failed" or tree["review_sha256"] != body["proposal_sha256"]:
                raise ValueError("The specialist tree changed. Reload the milestone result.")
            if historical and step["result_binding"].get("specialist_tree_sha256") == tree["review_sha256"]:
                raise ValueError("The historical specialist tree has not changed.")
            failed = [task for task in tree["tasks"] if task["state"] in {"failed", "cancelled"}]
            ids = json.dumps([task["id"] for task in failed])
            rows = db.execute("""SELECT id,
                CASE WHEN length(prompt)<=? THEN prompt END AS prompt,
                CASE WHEN length(result)<=? THEN result END AS result,
                CASE WHEN length(error)<=? THEN error END AS error,
                length(prompt) AS prompt_length,length(result) AS result_length,length(error) AS error_length
                FROM jobs WHERE id IN (SELECT value FROM json_each(?))""",
                (_MAX_FIELD, _MAX_FIELD, _MAX_FIELD, ids)).fetchall()
            records = {row["id"]: row for row in rows}
            tasks, bindings, contents = [], [], {}
            for task in failed:
                row = records.get(task["id"])
                if row is None:
                    raise ValueError("A specialist record is unavailable.")
                fields = {}
                for field in _FIELDS:
                    value, length = row[field], row[field + "_length"]
                    state = "empty" if not length else "withheld"
                    if (isinstance(value, str) and value and not _LEARNING_SECRET_MARKERS.search(value)
                            and not any(unicodedata.category(char) in {"Cc", "Cf", "Cs"} and char not in "\n\r\t"
                                        for char in value)):
                        state = "available"
                        contents[(task["id"], field)] = value
                    fields[field] = state
                    bindings.append([task["id"], field, length, _digest(value) if value is not None else None])
                tasks.append({"id": task["id"], "parent_id": task["parent_job_id"], "state": task["state"], "fields": fields})
            signature = _digest([body["goal_id"], body["step_id"], body["job_id"], tree["review_sha256"], tasks, bindings])
            response = {"goal_id": body["goal_id"], "step_id": body["step_id"], "job_id": body["job_id"],
                        "proposal_sha256": body["proposal_sha256"], "inspection_sha256": signature}
            if body["action"] == "list":
                response["tasks"] = tasks
            else:
                text = contents.get((body["task_id"], body["field"]))
                offset = body["offset"]
                if body["inspection_sha256"] != signature or text is None or offset >= len(text):
                    raise ValueError("The specialist inspection changed or the field is unavailable.")
                page = text[offset:offset + _PAGE]
                response.update(task_id=body["task_id"], field=body["field"], offset=offset, text=page,
                                next_offset=offset + len(page) if offset + len(page) < len(text) else None)
            db.commit()
            return response
        except Exception:
            db.rollback()
            raise
