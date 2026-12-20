"""Explicit re-review of a changed Goal result, without dispatch."""
import hashlib
import json
import re
import time

from .goal_allowance_review import _quiescent_worker
from .store import _LEARNING_SECRET_MARKERS, _valid_goal_checkpoint_shape


def _sha(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def goal_evidence_repair(service, body):
    if not isinstance(body, dict) or body.get("action") not in {"preview", "save"}:
        raise ValueError("Invalid evidence review request.")
    required = {"action", "goal_id", "step_index", "step_id", "job_id", "result_sha256", "excerpt", "evidence"}
    if body["action"] == "save":
        required |= {"review_sha256", "confirmed"}
    if (set(body) != required or body["action"] == "save" and body["confirmed"] is not True
            or any(not isinstance(body.get(key), str) or not re.fullmatch(r"[0-9a-f-]{36}", body[key])
                   for key in ("goal_id", "step_id", "job_id"))
            or type(body.get("step_index")) is not int or not 0 <= body["step_index"] < 10
            or not isinstance(body.get("result_sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", body["result_sha256"])
            or not isinstance(body.get("excerpt"), str) or not body["excerpt"].strip() or not 1 <= len(body["excerpt"]) <= 500
            or not isinstance(body.get("evidence"), str) or not 20 <= len(body["evidence"].strip()) <= 2000
            or any("\x00" in body[key] or _LEARNING_SECRET_MARKERS.search(body[key]) for key in ("excerpt", "evidence"))):
        raise ValueError("Invalid evidence review fields.")
    store = service.store
    with _quiescent_worker(service), store._lock:
        db = store.db
        db.execute("BEGIN IMMEDIATE" if body["action"] == "save" else "BEGIN")
        try:
            row = db.execute("SELECT * FROM goals WHERE id=?", (body["goal_id"],)).fetchone()
            if not row or row["state"] not in {"paused", "completed"}:
                raise ValueError("Pause the goal before reviewing changed evidence.")
            steps, criteria = json.loads(row["steps_json"]), json.loads(row["acceptance_json"])
            if not _valid_goal_checkpoint_shape(steps, criteria, row["current_step"]):
                raise ValueError("The saved goal checkpoint is invalid.")
            index = body["step_index"]
            if index >= len(steps) or index > row["current_step"] or index == row["current_step"] and row["state"] != "completed":
                raise ValueError("Only previously accepted milestones can be reviewed.")
            step = steps[index]
            binding = step.get("result_binding")
            history = step.get("evidence_revisions", [])
            from .goal_tree_settlement import goal_tree_review
            tree = goal_tree_review(store, body["goal_id"], body["step_id"], body["job_id"])
            tree_changed = (isinstance(binding, dict) and bool(tree["review_sha256"])
                            and binding.get("specialist_tree_sha256") != tree["review_sha256"])
            if (step["id"] != body["step_id"] or step.get("job_id") != body["job_id"] or step["state"] != "accepted"
                    or not isinstance(binding, dict) or binding.get("method") != "exact_result_excerpt"
                    or binding.get("job_id") != body["job_id"]
                    or not isinstance(binding.get("result_sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", binding["result_sha256"])
                    or binding["result_sha256"] == body["result_sha256"] and not tree_changed
                    or not isinstance(history, list) or len(history) >= 3
                    or set(step.get("accepted_criteria", [])) != set(step["criterion_ids"]) or not isinstance(step.get("evidence"), str)):
                raise ValueError("This milestone cannot be re-reviewed as changed evidence.")
            automatic_digest = binding.get("automatic_check_sha256")
            if "automatic_check_sha256" in binding:
                from .goal_result_check import configured_goal_json_check, configured_goal_json_criterion
                config = step.get("automatic_json_check")
                if (not isinstance(config, dict) or config.get("criterion_id") != step["criterion_ids"][0]
                        or criteria[index]["id"] != config["criterion_id"]
                        or criteria[index]["text"] != configured_goal_json_criterion(config)
                        or _LEARNING_SECRET_MARKERS.search(config["pointer"])
                        or _LEARNING_SECRET_MARKERS.search(config["expected_json"])
                        or _sha(json.dumps(config, sort_keys=True, separators=(",", ":"))) != automatic_digest):
                    raise ValueError("The original automatic evidence check changed or is unavailable.")
            job = db.execute("SELECT state,result,policy_json,parent_job_id FROM jobs WHERE id=?", (body["job_id"],)).fetchone()
            policy = json.loads(job["policy_json"] or "{}") if job else {}
            if (not job or job["state"] != "completed" or job["parent_job_id"] is not None or not isinstance(policy, dict)
                    or policy.get("goal_id") != body["goal_id"] or policy.get("goal_step_id") != body["step_id"]
                    or not isinstance(job["result"], str) or _sha(job["result"]) != body["result_sha256"]):
                raise ValueError("The exact goal-owned result changed or is unavailable.")
            if automatic_digest is not None and configured_goal_json_check(job["result"], config) != "matched":
                raise ValueError("The changed result no longer matches the original automatic check.")
            if (tree["status"] not in {"settled", "failed"} or automatic_digest is not None and tree["status"] != "settled"
                    or any(item["id"] in service._inflight for item in tree["tasks"])):
                raise ValueError("Wait for the goal task tree to settle before reviewing evidence.")
            if len(body["excerpt"]) < 8 and (automatic_digest is None or body["excerpt"] != job["result"]):
                raise ValueError("Short evidence must be the complete automatically checked result.")
            position = job["result"].find(body["excerpt"])
            if position < 0:
                raise ValueError("The cited excerpt is absent from the exact result.")
            receipt = {key: body[key] for key in required if key not in {"action", "review_sha256", "confirmed"}}
            receipt["evidence"] = body["evidence"].strip()
            receipt["previous_result_sha256"] = binding["result_sha256"]
            receipt["specialist_tree_sha256"] = tree["review_sha256"]
            receipt["specialist_tree_status"] = tree["status"]
            if automatic_digest is not None:
                receipt["automatic_check_sha256"] = automatic_digest
            receipt["review_sha256"] = _sha(json.dumps([dict(row), receipt], sort_keys=True, ensure_ascii=False, separators=(",", ":")))
            if body["action"] == "save":
                if body["review_sha256"] != receipt["review_sha256"]:
                    raise ValueError("Evidence checkpoint changed. Preview it again.")
                now = time.time()
                revision = {"evidence": step["evidence"], "accepted_at": step.get("accepted_at"), "result_binding": binding}
                if automatic_digest is not None:
                    # Preserve the machine-check observation and record the owner's
                    # separate review note alongside the prior binding.
                    revision["review_note"] = receipt["evidence"]
                    revision["review_sha256"] = receipt["review_sha256"]
                else:
                    step["evidence"] = receipt["evidence"]
                step["evidence_revisions"] = history + [revision]
                step["accepted_at"] = now
                step["result_binding"] = {"method": "exact_result_excerpt", "job_id": body["job_id"],
                    "result_sha256": body["result_sha256"], "excerpt_sha256": _sha(body["excerpt"]),
                    "excerpt_start": position, "excerpt_length": len(body["excerpt"]),
                    "specialist_tree_sha256": tree["review_sha256"]}
                if tree["status"] == "failed":
                    step["result_binding"]["owner_reviewed_incomplete_specialists"] = True
                if automatic_digest is not None:
                    step["result_binding"]["automatic_check_sha256"] = automatic_digest
                # Later results may have used the previous evidence in their
                # handoff. Keep their bindings intact and require an ordered
                # owner review of the impact before acceptance or dispatch.
                for later in steps[index + 1:]:
                    if later.get("state") not in {"accepted", "completed", "running"}:
                        continue
                    impacts = later.get("dependency_impact", [])
                    if not isinstance(impacts, list) or len(impacts) > 10 or any(not isinstance(item, dict) or not isinstance(item.get("step_id"), str) for item in impacts):
                        raise ValueError("The downstream impact checkpoint is invalid.")
                    later["dependency_impact"] = [item for item in impacts if item["step_id"] != step["id"]] + [
                        {"step_id": step["id"], "result_sha256": body["result_sha256"]}]
                db.execute("UPDATE goals SET steps_json=?,updated=? WHERE id=?", (json.dumps(steps, ensure_ascii=False), now, body["goal_id"]))
                db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'goal_evidence_rereviewed',?,?)",
                           (body["goal_id"], f"Owner re-reviewed changed result for milestone {index + 1}; prior evidence retained", now))
            db.commit()
        except Exception:
            db.rollback()
            raise
    return receipt if body["action"] == "preview" else {"goal": store.get_goal(body["goal_id"]), "continued": False}
