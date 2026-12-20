"""Explicitly reviewed, single tool-free corrective retry for a Goal content check."""
import hashlib
import json
import re
import time

from .goal_dispatch_window import dispatch_expired
from .goal_result_check import configured_goal_json_check, configured_goal_json_criterion
from .store import _valid_goal_checkpoint_shape


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _route(settings):
    from .task_service import _settings_binding
    binding = _settings_binding(settings)
    if (settings.provider != "omniroute" or settings.mode != "FREE" or settings.allow_paid is not False
            or settings.model not in binding["free_models"]):
        raise ValueError("Select a Strict Free gateway model with paid use disabled.")
    return {key: binding[key] for key in ("provider", "model", "endpoint_sha256")}


def _configuration(step, criterion, route):
    check = step.get("automatic_json_check")
    if (not isinstance(check, dict) or check.get("criterion_id") != criterion["id"]
            or configured_goal_json_criterion(check) != criterion["text"]):
        raise ValueError("Configure the exact content check first.")
    return {"version": 1, "route": route, "check_sha256": _digest(check)}


def goal_check_retry_request(service, body):
    if not isinstance(body, dict) or body.get("action") not in ("preview", "save"):
        raise ValueError("Invalid corrective retry request.")
    keys = {"action", "goal_id", "step_id", "enabled"}
    if body["action"] == "save":
        keys |= {"review_sha256", "confirmed"}
    if (set(body) != keys or any(not isinstance(body.get(k), str) or not re.fullmatch(r"[0-9a-f-]{36}", body[k])
                               for k in ("goal_id", "step_id")) or type(body["enabled"]) is not bool
            or body["action"] == "save" and (body["confirmed"] is not True or not isinstance(body["review_sha256"], str)
                or not re.fullmatch(r"[a-f0-9]{64}", body["review_sha256"]))):
        raise ValueError("Invalid corrective retry fields.")
    store = service.store
    with store._lock, store.db:
        store.db.execute("BEGIN IMMEDIATE")
        row = store.db.execute("SELECT * FROM goals WHERE id=?", (body["goal_id"],)).fetchone()
        if not row or row["state"] != "draft" or row["current_step"] != 0 or row["paid_authorized"] or row["workforce_id"] or row["workforce_revision"]:
            raise ValueError("Only an unstarted, non-paid goal without a Workforce can enable corrective retry.")
        steps, criteria = json.loads(row["steps_json"]), json.loads(row["acceptance_json"])
        if (not _valid_goal_checkpoint_shape(steps, criteria, 0) or any(s.get("state") != "pending" or s.get("job_id")
                or s.get("attempts") or s.get("prior_job_ids") for s in steps)):
            raise ValueError("The goal is no longer an untouched draft.")
        index = next((i for i, step in enumerate(steps) if step["id"] == body["step_id"]), None)
        if index is None:
            raise ValueError("The milestone changed.")
        step = steps[index]
        existing = step.get("automatic_check_retry")
        if not body["enabled"]:
            if not isinstance(existing, dict) or not isinstance(existing.get("route"), dict):
                raise ValueError("No reviewed corrective retry is enabled.")
            route = existing["route"]
            config = existing
        else:
            route = _route(service.settings_provider())
            config = _configuration(step, criteria[index], route)
        review = {"goal_id": body["goal_id"], "step_id": body["step_id"], "enabled": body["enabled"],
                  "previously_enabled": "automatic_check_retry" in step, "route": route, "maximum_retries": 1}
        review["review_sha256"] = _digest([dict(row), review, config])
        if body["action"] == "save":
            if body["review_sha256"] != review["review_sha256"]:
                raise ValueError("The corrective retry review changed. Preview it again.")
            if body["enabled"]:
                step["automatic_check_retry"] = config
            else:
                step.pop("automatic_check_retry", None)
            now = time.time()
            store.db.execute("UPDATE goals SET steps_json=?,updated=? WHERE id=?", (json.dumps(steps, ensure_ascii=False), now, body["goal_id"]))
            store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'goal_check_retry_reviewed',?,?)",
                             (body["goal_id"], f"Milestone {index + 1}: one tool-free corrective retry {'enabled' if body['enabled'] else 'disabled'}; no task started", now))
    return {"review": review} if body["action"] == "preview" else {"goal": store.get_goal(body["goal_id"]), "task_id": None, "continued": False}


def _corrective_source(store, goal, step, source_id):
    """Bind a correction to the exact settled, tool-free result that failed its check."""
    row = store.db.execute("SELECT id,state,parent_job_id,policy_json, "
                           "CASE WHEN length(result)<=100000 THEN result END AS result "
                           "FROM jobs WHERE id=?", (source_id,)).fetchone()
    try:
        policy = json.loads(row["policy_json"] or "{}") if row else None
        config = step["automatic_check_retry"]
        if (not row or row["state"] != "completed" or row["parent_job_id"] is not None
                or not isinstance(row["result"], str) or not row["result"].strip()
                or not isinstance(policy, dict) or policy.get("goal_id") != goal["id"]
                or policy.get("goal_step_id") != step["id"] or policy.get("request_budget_id") != goal["id"]
                or policy.get("goal_check_retry") != config or policy.get("tool_policy") != "deny"
                or policy.get("mode") != "FREE" or policy.get("allow_paid") is not False
                or any(policy.get(k) for k in ("swarm_tasks", "specialist_model", "specialist_connection_id", "external_allowed"))
                or store.db.execute("SELECT 1 FROM jobs WHERE parent_job_id=? LIMIT 1", (source_id,)).fetchone()):
            raise ValueError
        status = configured_goal_json_check(row["result"], step["automatic_json_check"])
        if status == "matched":
            raise ValueError
        return {"source_job_id": source_id, "result_sha256": hashlib.sha256(row["result"].encode()).hexdigest(),
                "check_sha256": _digest(step["automatic_json_check"]), "status": status}
    except (ValueError, TypeError, KeyError):
        raise ValueError("The corrective retry source changed or is unavailable; review the goal.") from None


def require_corrective_source(store, goal, step):
    marker = step.get("automatic_check_retry_source")
    if marker is None:
        # Older prepared corrections have no digest. They must never dispatch
        # using a source whose original result cannot be established. An
        # explicitly reviewed retry of a later failed legacy job is separate.
        prior = step.get("prior_job_ids", [])
        if (isinstance(prior, list) and 2 <= len(prior) <= 3
                and all(isinstance(job_id, str) for job_id in prior)
                and str(step.get("recovery_instruction", "")).startswith("Bounded recovery plan ")):
            failed = store.db.execute("SELECT state,parent_job_id,policy_json FROM jobs WHERE id=?", (prior[-1],)).fetchone()
            try:
                policy = json.loads(failed["policy_json"] or "{}") if failed else None
                if (failed and failed["state"] in {"failed", "cancelled"} and failed["parent_job_id"] is None
                        and isinstance(policy, dict) and policy.get("goal_id") == goal["id"]
                        and policy.get("goal_step_id") == step["id"] and policy.get("request_budget_id") == goal["id"]
                        and policy.get("goal_check_retry") == step.get("automatic_check_retry")):
                    return
            except (TypeError, ValueError):
                pass
        if (not isinstance(prior, list) or len(prior) > 3
                or str(step.get("recovery_instruction", "")).startswith("Corrective attempt for the same milestone")
                or any(store.db.execute("SELECT 1 FROM jobs WHERE id=? AND state='completed'", (job_id,)).fetchone()
                       for job_id in prior if isinstance(job_id, str))):
            raise ValueError("The corrective retry source was not bound; review the goal.")
        return
    prior = step.get("prior_job_ids")
    if (not isinstance(marker, dict) or not isinstance(prior, list) or not prior
            or marker.get("source_job_id") != prior[0]
            or marker != _corrective_source(store, goal, step, prior[0])):
        raise ValueError("The corrective retry source changed; review the goal.")


def retry_dispatch_policy(goal, step, settings, policy, store):
    """Restrict both attempts to the reviewed route, no tools and no delegation."""
    config = step.get("automatic_check_retry")
    if not config:
        return
    require_corrective_source(store, goal, step)
    route = _route(settings)
    if (goal.get("paid_authorized") or goal.get("workforce_id") or goal.get("workforce_revision")
            or config != {"version": 1, "route": route, "check_sha256": _digest(step.get("automatic_json_check"))}):
        raise ValueError("The corrective retry authority changed. Review the goal before continuing.")
    policy.update(tool_policy="deny", allow_paid=False, goal_check_retry=config)


def validate_retry_job(service, row, effective):
    policy = json.loads(row.get("policy_json") or "{}")
    config = policy.get("goal_check_retry")
    if (not isinstance(config, dict) or row.get("parent_job_id") or policy.get("tool_policy") != "deny"
            or policy.get("mode") != "FREE" or policy.get("allow_paid") is not False
            or any(policy.get(k) for k in ("swarm_tasks", "specialist_model", "specialist_connection_id", "external_allowed"))
            or effective.tool_policy != "deny" or config.get("route") != _route(effective)):
        raise ValueError("Corrective retry task policy is invalid.")
    goal = service.store.get_goal(policy.get("goal_id"))
    if not goal or goal["state"] != "active" or goal.get("paid_authorized") or goal.get("workforce_id") or goal.get("workforce_revision"):
        raise ValueError("Corrective retry goal is unavailable.")
    step = goal["steps"][goal["current_step"]]
    if (step.get("id") != policy.get("goal_step_id") or step.get("job_id") != row["id"]
            or step.get("automatic_check_retry") != config or config.get("check_sha256") != _digest(step.get("automatic_json_check"))):
        raise ValueError("Corrective retry task binding changed.")
    require_corrective_source(service.store, goal, step)


def prepare_corrective_retry(service, goal):
    """Atomically prepare at most one retry of a settled content mismatch. No dispatch here."""
    if not goal or goal.get("state") != "active":
        return False
    index = goal.get("current_step")
    if (type(index) is not int or not 0 <= index < len(goal.get("steps") or [])
            or not goal["steps"][index].get("automatic_check_retry")):
        return False
    store = service.store
    with store._lock, store.db:
        store.db.execute("BEGIN IMMEDIATE")
        row = store.db.execute("SELECT * FROM goals WHERE id=?", (goal["id"],)).fetchone()
        if not row or row["state"] != "active" or row["paid_authorized"] or row["workforce_id"] or row["workforce_revision"]:
            return False
        steps, criteria, index = json.loads(row["steps_json"]), json.loads(row["acceptance_json"]), row["current_step"]
        if not _valid_goal_checkpoint_shape(steps, criteria, index):
            return False
        step = steps[index]
        config = step.get("automatic_check_retry")
        if (not config or step.get("state") != "completed" or step.get("attempts") != 1
                or step.get("prior_job_ids") or step.get("recovery_instruction") or not step.get("job_id")):
            return False
        job = store.db.execute("SELECT * FROM jobs WHERE id=?", (step["job_id"],)).fetchone()
        if (not job or job["state"] != "completed" or job["parent_job_id"] is not None or not isinstance(job["result"], str)
                or not job["result"].strip() or store.db.execute("SELECT 1 FROM jobs WHERE parent_job_id=? LIMIT 1", (job["id"],)).fetchone()):
            return False
        policy = json.loads(job["policy_json"] or "{}")
        try:
            validate_retry_job(service, dict(job), service._job_settings(dict(job)))
            if policy.get("goal_check_retry") != config:
                return False
            status = configured_goal_json_check(job["result"], step["automatic_json_check"])
        except (ValueError, RuntimeError, TypeError, KeyError):
            return False
        if status == "matched":
            return False
        request = store.db.execute("SELECT limit_count,used FROM request_budgets WHERE id=?", (goal["id"],)).fetchone()
        token = store.db.execute("SELECT limit_count,reserved FROM token_budgets WHERE id=?", (goal["id"],)).fetchone()
        now = time.time()
        if (not request or not token or request["used"] >= request["limit_count"] or token["reserved"] >= token["limit_count"]
                or dispatch_expired(steps, now)):
            return False
        step["prior_job_ids"] = [job["id"]]
        step["automatic_check_retry_source"] = _corrective_source(store, goal, step, job["id"])
        step["replan_count"] = 1
        step["recovery_instruction"] = (f"Corrective attempt for the same milestone after the configured content check returned {status}. "
                                        "Recheck the required output format and exact criterion. Return only the requested result. No tools or delegation.")
        step.update(state="pending", job_id=None)
        store.db.execute("UPDATE goals SET steps_json=?,updated=? WHERE id=? AND state='active'", (json.dumps(steps, ensure_ascii=False), now, goal["id"]))
        store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'goal_check_retry_prepared',?,?)",
                         (goal["id"], f"Milestone {index + 1}: reviewed one-shot content correction prepared ({status})", now))
    return True
