"""Create one separately reviewed, unpaid draft from a stopped Goal."""
import hashlib
import json
import re

from .goal_recovery_tree import recovery_tree_snapshot
from .store import _LEARNING_SECRET_MARKERS, _valid_goal_checkpoint_shape


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _review_locked(store, goal_id, requests, tokens, note):
    row = store.db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
    if not row or row["state"] != "paused":
        raise ValueError("Only a paused goal can create a successor draft.")
    steps, criteria = json.loads(row["steps_json"]), json.loads(row["acceptance_json"])
    cursor = row["current_step"]
    if not _valid_goal_checkpoint_shape(steps, criteria, cursor):
        raise ValueError("The saved goal checkpoint is invalid.")
    store._require_prior_goal_bindings_locked(goal_id, cursor)
    step = steps[cursor]
    if not step.get("job_id") or step.get("state") not in {"pending", "running"}:
        raise ValueError("A settled failed milestone is required.")
    job = store.db.execute("SELECT state FROM jobs WHERE id=?", (step["job_id"],)).fetchone()
    if not job or job["state"] not in {"failed", "cancelled"}:
        raise ValueError("The current task has not failed or been cancelled.")
    request = store.db.execute("SELECT limit_count,used FROM request_budgets WHERE id=?", (goal_id,)).fetchone()
    token = store.db.execute("SELECT limit_count,reserved,reported,unreported FROM token_budgets WHERE id=?", (goal_id,)).fetchone()
    if (not request or not token or any(type(v) is not int or v < 0 for v in (*request, *token))
            or request["limit_count"] < 1 or token["limit_count"] < 100):
        raise ValueError("The saved allowance is unavailable.")
    exhausted = request["used"] >= request["limit_count"] or token["reserved"] >= token["limit_count"]
    if type(step.get("attempts")) is not int or (step["attempts"] < 3 and not exhausted):
        raise ValueError("The existing goal still has a retry allowance; review recovery first.")
    if store.db.execute("SELECT 1 FROM events WHERE task_id=? AND kind='goal_successor_created' LIMIT 1",
                        (goal_id,)).fetchone():
        raise ValueError("A successor draft was already created for this goal.")
    tree = recovery_tree_snapshot(store.db, goal_id, step)
    remaining = []
    prior_by_id = {item["id"]: (index, item) for index, item in enumerate(steps[:cursor])}
    for index, item in enumerate(steps[cursor:], cursor):
        if index > cursor and (item.get("state") != "pending" or item.get("job_id") or item.get("attempts")):
            raise ValueError("Later milestones are not untouched.")
        if item["state"] == "accepted" or len(item.get("criterion_ids", [])) != 1:
            raise ValueError("The remaining milestone mapping is invalid.")
        criterion = next((c for c in criteria if c["id"] == item["criterion_ids"][0]), None)
        if not criterion or _LEARNING_SECRET_MARKERS.search(criterion["text"]):
            raise ValueError("A remaining criterion cannot be safely copied.")
        source_prerequisites = []
        for dependency in item.get("depends_on", []):
            if dependency not in prior_by_id:
                continue
            source_index, source = prior_by_id[dependency]
            source_criterion = next((c for c in criteria if c["id"] == source["criterion_ids"][0]), None)
            binding = source.get("result_binding")
            if (source.get("state") != "accepted" or not isinstance(binding, dict)
                    or not isinstance(binding.get("result_sha256"), str)
                    or not re.fullmatch(r"[0-9a-f]{64}", binding["result_sha256"])
                    or not source_criterion or _LEARNING_SECRET_MARKERS.search(source_criterion["text"])):
                raise ValueError("A source prerequisite cannot be safely reviewed.")
            source_prerequisites.append({"step_id": dependency, "milestone": source_index + 1,
                                         "criterion": source_criterion["text"], "result_sha256": binding["result_sha256"]})
        remaining.append({"step_id": item["id"], "criterion": criterion["text"], "depends_on": item.get("depends_on", []),
                          "source_prerequisites": source_prerequisites})
    if not remaining or _LEARNING_SECRET_MARKERS.search(row["objective"]):
        raise ValueError("The remaining goal cannot be safely copied.")
    review = {"goal_id": goal_id, "objective": row["objective"], "remaining": remaining,
              "request_limit": requests, "token_limit": tokens, "owner_note": note,
              "source_tree_sha256": tree["sha256"], "paid_authorized": False}
    review["review_sha256"] = _digest([dict(row), dict(request), dict(token), review])
    return review


def prepare_successor_locked(store, spec, objective, criteria):
    """Called inside create_goal's write transaction, before the draft is inserted."""
    review = _review_locked(store, spec["goal_id"], spec["request_limit"], spec["token_limit"], spec["owner_note"])
    if (review["review_sha256"] != spec["review_sha256"] or objective != review["objective"]
            or criteria != [r["criterion"] for r in review["remaining"]]):
        raise ValueError("The source goal changed. Preview the successor again.")
    return review


def record_successor_locked(store, review, new_id, now):
    """Preserve only remaining explicit edges; old permissions and checks stay behind."""
    detail = json.dumps({"successor_id": new_id, "review_sha256": review["review_sha256"],
                         "source_tree_sha256": review["source_tree_sha256"], "owner_note": review["owner_note"]},
                        sort_keys=True)
    store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'goal_successor_created',?,?)",
                     (review["goal_id"], detail, now))
    store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'goal_successor_source',?,?)",
                     (new_id, json.dumps({"source_id": review["goal_id"], "review_sha256": review["review_sha256"]},
                                         sort_keys=True), now))


def successor_request(service, goal_id, action, requests, tokens, note, review_sha256=None):
    from .goal_live_recovery import goal_recovery_worker

    if (action not in {"preview_successor", "create_successor"}
            or not isinstance(goal_id, str) or not re.fullmatch(r"[0-9a-f-]{36}", goal_id)
            or type(requests) is not int or not 1 <= requests <= 100
            or type(tokens) is not int or not 100 <= tokens <= 10_000_000
            or not isinstance(note, str) or not 20 <= len(note.strip()) <= len(note) <= 500
            or any(ord(c) < 32 for c in note) or _LEARNING_SECRET_MARKERS.search(note)
            or action == "create_successor" and (not isinstance(review_sha256, str)
                                                 or not re.fullmatch(r"[0-9a-f]{64}", review_sha256))):
        raise ValueError("Invalid successor review fields.")
    store = service.store
    goal = store.get_goal(goal_id)
    if not goal or type(goal["current_step"]) is not int or not 0 <= goal["current_step"] < len(goal["steps"]):
        raise ValueError("The source checkpoint is unavailable.")
    job_id = goal["steps"][goal["current_step"]].get("job_id")
    with goal_recovery_worker(service, goal_id, job_id):
        if action == "preview_successor":
            with store.db:
                store.db.execute("BEGIN")
                review = _review_locked(store, goal_id, requests, tokens, note.strip())
            return {"review": review}
        # create_goal revalidates the review and records the source link atomically.
        with store.db:
            review = _review_locked(store, goal_id, requests, tokens, note.strip())
        if review["review_sha256"] != review_sha256:
            raise ValueError("The source goal changed. Preview the successor again.")
        spec = {"goal_id": goal_id, "request_limit": requests, "token_limit": tokens,
                "owner_note": note.strip(), "review_sha256": review_sha256}
        draft = store.create_goal(review["objective"], [r["criterion"] for r in review["remaining"]],
                                  request_limit=requests, token_limit=tokens, _successor=spec)
        return {"goal": draft, "task_id": None, "continued": False}
