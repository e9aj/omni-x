"""Owner-reviewed resume of an untouched paused Goal cursor.

The preview carries bounded metadata only. Existing dispatch remains responsible
for all provider, tool, budget and permission enforcement.
"""
import hashlib
import json
import re
import time

from .goal_handoff_preview import goal_handoff_preview
from .goal_dispatch_window import dispatch_expired, dispatch_window
from .store import _goal_dispatch_checkpoint, _valid_goal_checkpoint_shape


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def resume_policy_digest(policy):
    return _digest(policy)


def resume_plan_digest(goal, initial=False):
    # Activation changes state and timestamp. All dispatch-relevant plan fields
    # must remain identical across that transition.
    steps = goal["steps"]
    if steps and initial:
        # Starting a draft records the wall-clock window at activation. Its
        # reviewed duration is fixed, while the start time is assigned locally.
        window = steps[0].get("dispatch_window")
        if isinstance(window, dict):
            if goal.get("state") == "active" and window.get("started_at") != goal.get("updated"):
                raise ValueError("The initial dispatch window changed. Review start again.")
            steps = [steps[0] | {"dispatch_window": window | {"started_at": None}}, *steps[1:]]
    return _goal_dispatch_checkpoint(goal | {"steps": steps, "state": "paused", "updated": 0})


def _preview(service, goal_id, starting=False):
    from .task_service import _task_policy

    goal = service.store.get_goal(goal_id)
    expected_state = "draft" if starting else "paused"
    if (not goal or goal["state"] != expected_state or not _valid_goal_checkpoint_shape(
            goal["steps"], goal["acceptance_criteria"], goal["current_step"])):
        raise ValueError(f"A valid {expected_state} goal is required for execution review.")
    cursor = goal["current_step"]
    step = goal["steps"][cursor]
    if step["state"] != "pending" or step.get("job_id") is not None:
        raise ValueError("Review the current task or milestone before resuming.")
    if starting and (cursor != 0 or any(s.get("state") != "pending" or s.get("job_id")
            or s.get("attempts") or s.get("prior_job_ids") for s in goal["steps"])):
        raise ValueError("Only an untouched draft can be reviewed for start.")
    window = dispatch_window(goal["steps"])
    if starting and window and window["started_at"] is not None:
        raise ValueError("The draft dispatch window already started.")
    if not starting and window and dispatch_expired(goal["steps"], time.time()):
        raise ValueError("The goal dispatch window has expired or is invalid.")
    bindings = service.store.goal_evidence_bindings(goal_id)
    if len(bindings) < cursor or any(item["status"] != "current" for item in bindings[:cursor]):
        raise ValueError("Review prior milestone evidence before resuming.")
    if goal.get("workforce_id") or goal.get("workforce_revision"):
        service._validated_goal_workforce(goal.get("workforce_id"), goal.get("workforce_revision"))
    request, token = goal.get("request_budget"), goal.get("token_budget")
    if (not isinstance(request, dict) or not isinstance(token, dict)
            or any(type(v) is not int or v < 0 for v in
                   (request.get("limit_count"), request.get("used"), token.get("limit_count"),
                    token.get("reserved"), token.get("reported"), token.get("unreported")))
            or request["used"] >= request["limit_count"] or token["reserved"] >= token["limit_count"]):
        raise ValueError("The saved allowance is unavailable or exhausted. Review it before resuming.")
    settings = service.settings_provider()
    policy = _task_policy(settings)
    policy["allow_paid"] = settings.allow_paid is True and goal["paid_authorized"] is True
    handoff = goal_handoff_preview(service, goal)
    if not handoff or handoff.get("status") != "ready":
        raise ValueError("The current milestone handoff cannot be verified.")
    last = service.store.db.execute("SELECT coalesce(max(id),0) FROM events WHERE task_id=? AND kind IN ('goal_resume_reviewed','goal_start_reviewed')",
                                    (goal_id,)).fetchone()[0]
    review = {"goal_id": goal_id, "step_index": cursor, "step_id": step["id"],
              "operation": "start" if starting else "resume",
              "request_limit": request["limit_count"], "requests_used": request["used"],
              "token_limit": token["limit_count"], "tokens_reserved": token["reserved"],
              "tokens_reported": token["reported"], "tokens_unreported": token["unreported"],
              "runtime_mode": settings.mode, "tool_policy": settings.tool_policy,
              "provider": settings.provider, "model": settings.model,
              "dispatch_expires_at": window["started_at"] + window["seconds"] if window and window["started_at"] else None,
              "dispatch_window_seconds": window["seconds"] if window else None,
              "paid_use_enabled": bool(policy["allow_paid"] and settings.mode != "FREE"),
              "handoff_sha256": handoff["handoff_sha256"]}
    review["review_sha256"] = _digest([review, _goal_dispatch_checkpoint(goal), request, token, policy, last])
    return review, resume_policy_digest(policy), resume_plan_digest(goal, initial=starting)


def reviewed_goal_resume(service, goal_id, action, proposal_sha256=None):
    starting = action in {"preview_start", "reviewed_start"}
    saving = action in {"reviewed_start", "reviewed_resume"}
    if (not isinstance(goal_id, str) or not re.fullmatch(r"[0-9a-f-]{36}", goal_id)
            or action not in {"preview_resume", "reviewed_resume", "preview_start", "reviewed_start"}
            or saving and (not isinstance(proposal_sha256, str)
                or not re.fullmatch(r"[0-9a-f]{64}", proposal_sha256))):
        raise ValueError("Invalid resume review request.")
    # The activation lock also serialises against other starts and restart recovery.
    with service._goal_activation_lock:
        store = service.store
        with store._lock:
            db = store.db
            db.execute("BEGIN IMMEDIATE" if saving else "BEGIN")
            try:
                review, policy_digest, plan_digest = _preview(service, goal_id, starting)
                if saving:
                    if proposal_sha256 != review["review_sha256"]:
                        raise ValueError("The goal, allowance or policy changed. Review execution again.")
                    kind = "goal_start_reviewed" if starting else "goal_resume_reviewed"
                    db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,?,?,?)",
                               (goal_id, kind, f"Owner approved execution review {proposal_sha256}; current policy still applies.", time.time()))
                db.commit()
            except Exception:
                db.rollback()
                raise
            if not saving:
                return {"review": review}
            # Recheck the exact reviewed policy when the existing queue creates work.
            return service.goal_action(goal_id, "start" if starting else "resume", _expected_resume_policy=policy_digest,
                                       _expected_resume_plan=plan_digest, _expected_initial_start=starting)
