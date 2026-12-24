"""Explicit, bounded, tool-free comparison of a saved Workforce proposal.

Trials use two ordinary durable jobs and the shared Strict Free runtime. The
event ledger stores bindings and ratings only; test text stays in the jobs.
"""

import hashlib
import json
import math
import re
import time
import uuid

from .providers import verified_zero_price_route
from .usage_evidence import unreported_usage_tasks
from .workforce_trial_history import MAX_ATTEMPTS, digest as history_digest, lineage

REQUEST_LIMIT = 2
TOKEN_LIMIT = 32768
OUTPUT_LIMIT = 512


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f-]{36}", value):
        raise ValueError("Invalid trial identifier")
    return value


def _trial_prompts(baseline, candidate, case):
    return {side: "Complete the test case using the supplied specialist instruction. Return only your answer. "
                  "Tools and delegation are unavailable.\n" +
                  json.dumps({"instruction": instruction, "test_case": case}, ensure_ascii=False, separators=(",", ":"))
            for side, instruction in (("baseline", baseline), ("candidate", candidate))}


def _plan(service, ident, case):
    from .store import _LEARNING_SECRET_MARKERS
    from .task_service import _settings_binding
    if (not isinstance(case, str) or not 8 <= len(case.strip()) <= 1500 or "\x00" in case
            or _LEARNING_SECRET_MARKERS.search(case)):
        raise ValueError("Use a bounded, non-sensitive test case of 8 to 1500 characters")
    case = case.strip()
    store, settings = service.store, service.settings_provider()
    route = _settings_binding(settings)
    if (settings.mode != "FREE" or settings.provider not in {"omniroute", "openrouter"}
            or (settings.provider == "openrouter" and settings.model == "openrouter/free")
            or not verified_zero_price_route(settings.provider, settings.model, settings)):
        raise ValueError("Select a verified zero-price route in Strict Free before preparing a trial")
    proposal = store.workforce_improvement_proposal(_identifier(ident))
    if (not proposal or proposal["state"] != "pending"
            or store._current_improvement_evidence(proposal) != proposal["evidence"]):
        raise ValueError("The proposal or its evidence changed; refresh it before a trial")
    source = store.goal_workforce_version(proposal["workforce_id"], proposal["source_revision"])
    members = [t for t in (source or {}).get("tasks", []) if isinstance(t, dict)
               and t.get("agent_id") == proposal["agent_id"] and t.get("role") == proposal["agent_role"]]
    if len(members) != 1:
        raise ValueError("The exact source specialist is unavailable")
    baseline, candidate = members[0].get("prompt"), proposal["proposed_instruction"]
    if any(not isinstance(s, str) or not 1 <= len(s) <= 8000 or _LEARNING_SECRET_MARKERS.search(s)
           for s in (baseline, candidate)):
        raise ValueError("The saved instructions are unsuitable for a trial")
    # The proposal may change the prompt only, never tools, identity or routing.
    prompts = _trial_prompts(baseline, candidate, case)
    binding = {"proposal_id": ident, "source_revision": proposal["source_revision"],
               "evidence_sha256": proposal["evidence_sha256"], "route_sha256": _hash(route),
               "prompt_sha256": {side: _hash(prompt) for side, prompt in prompts.items()},
               "request_limit": REQUEST_LIMIT, "token_limit": TOKEN_LIMIT, "output_limit": OUTPUT_LIMIT}
    return binding | {"review_sha256": _hash(binding), "provider": settings.provider, "model": settings.model,
                      "baseline": baseline, "candidate": candidate, "test_case": case, "prompts": prompts}


def _created(store, ident):
    return lineage(store, ident)[1]


def _public(plan):
    return {key: plan[key] for key in ("proposal_id", "source_revision", "evidence_sha256", "route_sha256", "review_sha256", "provider", "model",
                                        "baseline", "candidate", "test_case", "request_limit", "token_limit", "output_limit")}


def _start_review(store, plan_digest, attempts):
    # Include current measured usage, including late-arriving records, before
    # authorising another pair of requests. No prior text is returned.
    history = [_summarise_receipt(store, attempt["receipt"]) for attempt in attempts]
    return (history_digest([plan_digest, attempts, history]) if attempts else plan_digest), history


def _start(service, ident, case, digest):
    from .task_service import _task_policy
    from dataclasses import replace
    store = service.store
    with store._lock, store.db:
        store.db.execute("BEGIN IMMEDIATE")
        attempts, active, previous = lineage(store, ident)
        if active:
            raise ValueError("A trial already exists for this proposal; review it before proceeding")
        if len(attempts) >= MAX_ATTEMPTS:
            raise ValueError("The maximum number of trial attempts has been reached")
        plan = _plan(service, ident, case)
        if digest != _start_review(store, plan["review_sha256"], attempts)[0]:
            raise ValueError("The trial plan changed; review it again")
        settings = service.settings_provider()
        from .task_service import _settings_binding
        if (settings.mode != "FREE" or _hash(_settings_binding(settings)) != plan["route_sha256"]
                or not verified_zero_price_route(settings.provider, settings.model, settings)):
            raise ValueError("The Strict Free route changed; review it again")
        policy = _task_policy(replace(settings, mode="FREE", allow_paid=False, tool_policy="deny"))
        trial = str(uuid.uuid4()); now = time.time()
        jobs = {side: str(uuid.uuid4()) for side in ("baseline", "candidate")}
        receipt = {key: plan[key] for key in ("proposal_id", "source_revision", "evidence_sha256", "route_sha256",
                                            "prompt_sha256", "review_sha256", "provider", "model")}
        receipt.update(trial_id=trial, jobs=jobs)
        if previous:
            receipt["previous_retirement_sha256"] = previous
        store.db.execute("INSERT INTO request_budgets(id,limit_count,used,created) VALUES (?,?,0,?)", (trial, REQUEST_LIMIT, now))
        store.db.execute("INSERT INTO token_budgets(id,limit_count,created) VALUES (?,?,?)", (trial, TOKEN_LIMIT, now))
        for side, job in jobs.items():
            job_policy = policy | {"request_budget_id": trial, "specialist_tools": [],
                                   "workforce_trial": {"proposal_id": ident, "trial_id": trial, "side": side}}
            store.db.execute("INSERT INTO jobs(id,prompt,state,created,updated,priority,policy_json) VALUES (?,?,'queued',?,?,0,?)",
                             (job, plan["prompts"][side], now, now, json.dumps(job_policy, sort_keys=True)))
        store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'workforce_trial_created',?,?)",
                         (ident, json.dumps(receipt, sort_keys=True), now))
    service.start(); service._wake.set()
    return {"trial_id": trial, "state": "queued", "continued": False}


def validate_trial_job(service, row, effective):
    """Revalidate the exact approved plan and restrictive policy at dispatch."""
    store = service.store
    policy = json.loads(row.get("policy_json") or "{}")
    trial = policy.get("workforce_trial")
    if (not isinstance(trial, dict) or set(trial) != {"proposal_id", "trial_id", "side"}
            or trial["side"] not in {"baseline", "candidate"} or row.get("parent_job_id") is not None
            or row.get("session_id") is not None
            or policy.get("request_budget_id") != trial["trial_id"] or policy.get("specialist_tools") != []
            or any(key in policy for key in ("swarm_tasks", "specialist_connection_id", "specialist_model", "reviewed_workforce_knowledge"))
            or effective.mode != "FREE" or effective.allow_paid or effective.tool_policy != "deny"):
        raise ValueError("Trial execution policy is unavailable")
    receipt = _created(store, _identifier(trial["proposal_id"]))
    side = trial["side"]
    if (not receipt or receipt["trial_id"] != trial["trial_id"] or receipt["jobs"].get(side) != row["id"]
            or receipt["prompt_sha256"].get(side) != _hash(row["prompt"])):
        raise ValueError("Trial job binding changed")
    case = json.loads(row["prompt"].split("\n", 1)[1])["test_case"]
    plan = _plan(service, trial["proposal_id"], case)
    if plan["review_sha256"] != receipt["review_sha256"] or (effective.provider, effective.model) != (receipt["provider"], receipt["model"]):
        raise ValueError("Trial evidence or route changed; owner review required")
    return receipt


def _summarise_receipt(store, receipt):
    result = {key: receipt[key] for key in ("trial_id", "proposal_id", "source_revision", "provider", "model", "review_sha256")}
    result["sides"] = {}
    # A runtime usage record must belong to exactly one trial side. Reusing
    # a link would otherwise make both measurements appear independently metered.
    runtime_links = {}
    for side, job_id in receipt["jobs"].items():
        links = store.db.execute("SELECT detail FROM events WHERE task_id=? AND kind='workforce_trial_runtime_task' LIMIT 2", (job_id,)).fetchall()
        runtime_links[side] = links[0]["detail"] if len(links) == 1 and isinstance(links[0]["detail"], str) else None
    for side, job_id in receipt["jobs"].items():
        job = store.db.execute("SELECT state,started,finished,result FROM jobs WHERE id=?", (job_id,)).fetchone()
        task_id = runtime_links[side]
        if not task_id or list(runtime_links.values()).count(task_id) != 1:
            task_id = None
        usage = store.db.execute("SELECT provider,model,input_tokens,output_tokens FROM usage WHERE task_id=?", (task_id,)).fetchall() if task_id else []
        missing = unreported_usage_tasks(store.db, [task_id]) if task_id else {None}
        valid = bool(usage and not missing and all((r["provider"], r["model"]) == (receipt["provider"], receipt["model"])
                                                  and type(r["input_tokens"]) is int and type(r["output_tokens"]) is int
                                                  and r["input_tokens"] >= 0 and r["output_tokens"] >= 0 for r in usage))
        duration = None
        if job and isinstance(job["finished"], (int, float)) and isinstance(job["started"], (int, float)):
            elapsed = job["finished"] - job["started"]
            if math.isfinite(elapsed) and elapsed >= 0:
                duration = elapsed
        result["sides"][side] = {"job_id": job_id, "state": job["state"] if job else "unavailable", "duration_seconds": duration,
                                "reported_tokens": sum(r["input_tokens"] + r["output_tokens"] for r in usage) if valid else None,
                                "result_sha256": _hash(job["result"]) if job and job["state"] == "completed"
                                and isinstance(job["result"], str) and job["result"].strip() else None}
    from .workforce_trial_rating_review import rating_history
    ratings = rating_history(store, receipt["trial_id"])
    result["ratings"] = {key: ratings[key] for key in ("snapshot_sha256", "ratings")} if ratings else None
    result["rating_corrections"] = ratings["corrections"] if ratings else 0
    result["state"] = "rated" if result["ratings"] else "settled" if all(s["state"] in {"completed", "failed", "cancelled"} for s in result["sides"].values()) else "running"
    return result


def _summary(store, ident):
    attempts, active, _ = lineage(store, ident)
    if not attempts:
        return {"state": "none"}
    result = _summarise_receipt(store, active or attempts[-1]["receipt"])
    incomplete = (result["state"] == "settled" and any(
        side["state"] != "completed" or side["result_sha256"] is None or side["reported_tokens"] is None
        for side in result["sides"].values()))
    proposal = store.workforce_improvement_proposal(ident) if active else None
    superseded = bool(proposal and proposal["state"] == "pending" and result["state"] != "running"
                      and (active.get("source_revision") != proposal["source_revision"]
                           or active.get("evidence_sha256") != proposal["evidence_sha256"]
                           or (result.get("ratings") is not None and isinstance(result["ratings"], dict)
                               and result["ratings"].get("snapshot_sha256") !=
                               _hash({k: result[k] for k in ("trial_id", "review_sha256", "sides")}))))
    result.update(attempt_count=len(attempts), max_attempts=MAX_ATTEMPTS,
                  can_retire=bool(active and (incomplete or superseded)))
    if not active:
        result["state"] = "retired"
    if len(attempts) > 1 or not active:
        result["history"] = [_summarise_receipt(store, attempt["receipt"]) | {"retired": bool(attempt["retirement"])}
                             for attempt in attempts]
    return result


def workforce_trial(service, ident, body):
    """Local review operations. Only an explicitly confirmed start queues work."""
    ident = _identifier(ident)
    if not isinstance(body, dict):
        raise ValueError("Invalid trial request")
    action = body.get("action")
    if isinstance(action, str) and action.startswith("corroboration_"):
        from .workforce_corroboration import workforce_corroboration
        return workforce_corroboration(service, ident, body | {"action": action.removeprefix("corroboration_")})
    if action == "preview" and set(body) == {"action", "test_case"}:
        with service.store._lock:
            attempts, active, _ = lineage(service.store, ident)
            if active or len(attempts) >= MAX_ATTEMPTS:
                raise ValueError("An active trial exists or the trial attempt limit was reached")
            plan = _public(_plan(service, ident, body["test_case"]))
            digest, history = _start_review(service.store, plan["review_sha256"], attempts)
            return plan | {"review_sha256": digest, "prior_attempts": history}
    if action == "start" and set(body) == {"action", "test_case", "review_sha256", "confirmed"} and body["confirmed"] is True:
        return _start(service, ident, body["test_case"], body["review_sha256"])
    if action in {"retire_preview", "retire"}:
        from .workforce_trial_retirement import retire_trial
        return retire_trial(service, ident, body)
    if action in {"rating_correction_preview", "rating_correction_save"}:
        from .workforce_trial_rating_review import review_rating_correction
        return review_rating_correction(service, ident, body)
    if action in {"approval_preview", "approve"}:
        from .workforce_trial_approval import review_or_approve_trial
        return review_or_approve_trial(service.store, ident, body)
    if action == "comparison" and set(body) == {"action"}:
        from .workforce_trial_comparison import trial_comparison
        return trial_comparison(service.store, ident)
    if action not in {"status", "review", "rate", "result_page"}:
        raise ValueError("Explicit trial review is required")
    store = service.store
    with store._lock:
        summary = _summary(store, ident)
        if action == "status" and set(body) == {"action"}:
            return summary
        if action not in {"review", "rate", "result_page"} or not summary.get("sides") or summary["state"] == "retired":
            raise ValueError("No completed trial is available")
        if any(s["state"] != "completed" or not s["result_sha256"] or s["reported_tokens"] is None
               for s in summary["sides"].values()):
            raise ValueError("Both trial results and reported usage are required for comparison")
        snapshot = _hash({k: summary[k] for k in ("trial_id", "review_sha256", "sides")})
        from .workforce_trial_result_pages import result_material
        if action == "result_page":
            if (set(body) != {"action", "snapshot_sha256", "side", "offset"}
                    or body["side"] not in ("baseline", "candidate")):
                raise ValueError("Invalid trial result page.")
            return result_material(store, summary, body["snapshot_sha256"], body["side"], body["offset"])
        if action == "review" and set(body) == {"action"}:
            return {"summary": summary, **result_material(store, summary, snapshot)}
        if (action != "rate" or set(body) != {"action", "snapshot_sha256", "ratings", "confirmed"}
                or body["confirmed"] is not True or body["snapshot_sha256"] != snapshot
                or not isinstance(body["ratings"], dict) or set(body["ratings"]) != {"baseline", "candidate"}
                or any(type(v) is not int or not 1 <= v <= 5 for v in body["ratings"].values())):
            raise ValueError("Review the current results and provide both quality ratings")
        with store.db:
            store.db.execute("BEGIN IMMEDIATE")
            current = _summary(store, ident)
            if current.get("ratings") is not None or _hash({k: current[k] for k in ("trial_id", "review_sha256", "sides")}) != snapshot:
                raise ValueError("Trial results changed or were already rated")
            result_material(store, current, snapshot)
            detail = {"snapshot_sha256": snapshot, "ratings": body["ratings"]}
            store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'workforce_trial_rated',?,?)",
                             (current["trial_id"], json.dumps(detail, sort_keys=True), time.time()))
        return _summary(store, ident)
