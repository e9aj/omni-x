"""Owner review of downstream results affected by corrected Goal evidence."""
import hashlib
import json
import re
import time

from .goal_allowance_review import _quiescent_worker
from .goal_recovery_tree import MAX_TASKS
from .store import _LEARNING_SECRET_MARKERS, _valid_goal_checkpoint_shape


def _hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def goal_dependency_impact(service, body):
    if not isinstance(body, dict) or body.get("action") not in {"inspect", "preview", "save"}:
        raise ValueError("Invalid dependency impact request.")
    action = body["action"]
    keys = {"action", "goal_id", "step_index", "step_id", "job_id"}
    if action != "inspect":
        keys |= {"snapshot_sha256", "note"}
    if action == "save":
        keys |= {"review_sha256", "confirmed"}
    if (set(body) != keys or any(not isinstance(body.get(k), str) or not re.fullmatch(r"[0-9a-f-]{36}", body[k])
                                for k in ("goal_id", "step_id", "job_id"))
            or type(body.get("step_index")) is not int or not 0 <= body["step_index"] < 10
            or action != "inspect" and (not isinstance(body["snapshot_sha256"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", body["snapshot_sha256"]) or not isinstance(body["note"], str)
                or not 20 <= len(body["note"].strip()) <= 2000 or "\x00" in body["note"] or _LEARNING_SECRET_MARKERS.search(body["note"]))
            or action == "save" and body["confirmed"] is not True):
        raise ValueError("Invalid dependency impact fields.")
    store = service.store
    with _quiescent_worker(service), store._lock:
        db = store.db
        db.execute("BEGIN IMMEDIATE" if action == "save" else "BEGIN")
        try:
            row = db.execute("SELECT * FROM goals WHERE id=?", (body["goal_id"],)).fetchone()
            if not row or row["state"] not in {"paused", "completed"}:
                raise ValueError("Pause the goal before reviewing downstream impact.")
            steps, criteria = json.loads(row["steps_json"]), json.loads(row["acceptance_json"])
            index = body["step_index"]
            if not _valid_goal_checkpoint_shape(steps, criteria, row["current_step"]) or index >= len(steps):
                raise ValueError("Invalid goal checkpoint.")
            step = steps[index]
            impacts = step.get("dependency_impact")
            if (step["id"] != body["step_id"] or step.get("job_id") != body["job_id"]
                    or step["state"] not in {"accepted", "completed"} or not isinstance(impacts, list)
                    or not 1 <= len(impacts) <= 9 or index > row["current_step"]
                    or index == row["current_step"] and step["state"] == "accepted" and row["state"] != "completed"):
                raise ValueError("This milestone has no reviewable downstream impact.")
            tree = db.execute("""WITH RECURSIVE tree(id) AS (SELECT id FROM jobs WHERE id=? UNION
                SELECT jobs.id FROM jobs JOIN tree ON jobs.parent_job_id=tree.id LIMIT ?)
                SELECT jobs.id,jobs.state FROM jobs JOIN tree ON jobs.id=tree.id""",
                (body["job_id"], MAX_TASKS + 1)).fetchall()
            if len(tree) > MAX_TASKS:
                raise ValueError("The downstream task tree exceeds the review limit.")
            if any(item["state"] in {"queued", "running"} or item["id"] in service._inflight for item in tree):
                raise ValueError("Wait for the downstream task tree to settle.")
            bindings = store.goal_evidence_bindings(body["goal_id"])
            if bindings[index]["status"] != "upstream_review_required" or any(b["status"] != "current" for b in bindings[:index]):
                raise ValueError("Review earlier evidence in order before this milestone.")
            sources, seen = [], set()
            for impact in impacts:
                if (not isinstance(impact, dict) or set(impact) != {"step_id", "result_sha256"}
                        or not isinstance(impact["step_id"], str) or impact["step_id"] in seen):
                    raise ValueError("Invalid downstream impact checkpoint.")
                source_index = next((i for i, s in enumerate(steps[:index]) if s["id"] == impact["step_id"]), None)
                if source_index is None:
                    raise ValueError("Invalid upstream milestone.")
                source = steps[source_index]
                if (source["result_binding"]["result_sha256"] != impact["result_sha256"]
                        or not isinstance(source.get("evidence"), str) or len(source["evidence"]) > 2000
                        or _LEARNING_SECRET_MARKERS.search(source["evidence"])):
                    raise ValueError("Upstream evidence changed. Review it again first.")
                seen.add(impact["step_id"])
                sources.append({"step_index": source_index, "step_id": source["id"], "job_id": source["job_id"],
                                "result_sha256": impact["result_sha256"], "evidence": source.get("evidence")})
            job = db.execute("SELECT state,result,policy_json,parent_job_id FROM jobs WHERE id=?", (body["job_id"],)).fetchone()
            policy = json.loads(job["policy_json"] or "{}") if job else {}
            if (not job or job["state"] != "completed" or job["parent_job_id"] is not None or not isinstance(job["result"], str)
                    or not job["result"].strip() or not isinstance(policy, dict) or policy.get("goal_id") != body["goal_id"]
                    or policy.get("goal_step_id") != body["step_id"]):
                raise ValueError("The exact downstream goal result is unavailable.")
            evidence = step.get("evidence")
            if evidence is not None and (not isinstance(evidence, str) or len(evidence) > 2000 or _LEARNING_SECRET_MARKERS.search(evidence)):
                raise ValueError("The saved downstream evidence cannot be safely reviewed here.")
            snapshot = {"goal_id": body["goal_id"], "step_index": index, "step_id": body["step_id"], "job_id": body["job_id"],
                        "result_sha256": _hash(job["result"]), "sources": sorted(sources, key=lambda item: item["step_index"]),
                        "existing_evidence": step.get("evidence")}
            snapshot["snapshot_sha256"] = _hash(json.dumps([dict(row), snapshot], sort_keys=True, ensure_ascii=False, separators=(",", ":")))
            if action != "inspect":
                if body["snapshot_sha256"] != snapshot["snapshot_sha256"]:
                    raise ValueError("The impact checkpoint changed. Inspect it again.")
                snapshot["note"] = body["note"].strip()
                snapshot["review_sha256"] = _hash(json.dumps(snapshot, sort_keys=True, ensure_ascii=False, separators=(",", ":")))
            if action == "save":
                if body["review_sha256"] != snapshot["review_sha256"]:
                    raise ValueError("The reviewed impact changed. Preview it again.")
                history = step.get("dependency_reviews", [])
                if not isinstance(history, list) or len(history) >= 30:
                    raise ValueError("The dependency review history is full or invalid.")
                now = time.time()
                step["dependency_reviews"] = history + [{"sources": snapshot["sources"], "result_sha256": snapshot["result_sha256"],
                                                           "note": snapshot["note"], "reviewed_at": now}]
                del step["dependency_impact"]
                db.execute("UPDATE goals SET steps_json=?,updated=? WHERE id=?", (json.dumps(steps, ensure_ascii=False), now, body["goal_id"]))
                db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'goal_dependency_impact_reviewed',?,?)",
                           (body["goal_id"], f"Owner reviewed upstream impact on milestone {index + 1}; existing result binding retained", now))
            db.commit()
        except Exception:
            db.rollback()
            raise
    return snapshot if action != "save" else {"goal": store.get_goal(body["goal_id"]), "continued": False}
