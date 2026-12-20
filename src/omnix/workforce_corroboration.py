"""One explicitly authorised, independent corroboration case for a rated trial.

The existing trial remains the primary evidence. This optional pair has its own
bounded budget and never changes instructions, approvals or permissions.
"""
import json
import re
import time
import uuid

from .workforce_trial_history import digest


def _events(store, proposal_id):
    rows = store.db.execute("""SELECT kind,detail FROM events WHERE task_id=? AND kind IN
        ('workforce_corroboration_created','workforce_corroboration_rated','workforce_corroboration_retired')
        ORDER BY id LIMIT 4""", (proposal_id,)).fetchall()
    records = {}
    try:
        for row in rows:
            key = row["kind"].removeprefix("workforce_corroboration_")
            if key in records or not isinstance(json.loads(row["detail"]), dict):
                raise ValueError
            records[key] = json.loads(row["detail"])
        if (len(records) > 3 or records and next(iter(records)) != "created"
                or "retired" in records and list(records)[-1] != "retired"):
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("Corroboration history is invalid.") from None
    return records


def _primary(store, ident):
    from .workforce_trial_approval import trial_approval_review
    proposal = store.workforce_improvement_proposal(ident)
    if not proposal:
        raise ValueError("The proposal is unavailable.")
    review = trial_approval_review(store, proposal, include_corroboration=False)
    if not review:
        raise ValueError("Rate the primary trial first.")
    return proposal, review


def _plan(service, ident, case):
    from .workforce_trial import _plan as trial_plan, _public
    from .workforce_trial_history import lineage
    store = service.store
    proposal, primary = _primary(store, ident)
    if proposal["state"] != "pending" or store._current_improvement_evidence(proposal) != proposal["evidence"]:
        raise ValueError("The pending proposal evidence changed.")
    _, original, _ = lineage(store, ident)
    plan = trial_plan(service, ident, case)
    if not original or plan["route_sha256"] != original["route_sha256"]:
        raise ValueError("Use the same reviewed Strict Free route as the primary trial.")
    row = store.db.execute("SELECT prompt FROM jobs WHERE id=?", (original["jobs"]["baseline"],)).fetchone()
    try:
        original_case = json.loads(row["prompt"].split("\n", 1)[1])["test_case"]
    except (TypeError, KeyError, IndexError, ValueError):
        raise ValueError("The primary case is unavailable.") from None
    if " ".join(original_case.split()).casefold() == " ".join(plan["test_case"].split()).casefold():
        raise ValueError("Provide a distinct corroboration case.")
    binding = {"primary_review_sha256": primary["review_sha256"], "plan_sha256": plan["review_sha256"]}
    return plan, binding, _public(plan) | binding | {"review_sha256": digest(binding)}


def _receipt_summary(store, receipt):
    from .workforce_trial import _summarise_receipt
    return _summarise_receipt(store, receipt)


def _verify_receipt(store, receipt, proposal):
    """Check the exact instruction, job and restrictive policy before using ratings."""
    from .workforce_trial import _trial_prompts, REQUEST_LIMIT, TOKEN_LIMIT, OUTPUT_LIMIT
    from .workforce_trial_history import lineage
    try:
        _, primary, _ = lineage(store, proposal["id"])
        source = store.goal_workforce_version(proposal["workforce_id"], receipt["source_revision"])
        members = [m for m in (source or {}).get("tasks", []) if isinstance(m, dict)
                   and m.get("agent_id") == proposal["agent_id"] and m.get("role") == proposal["agent_role"]]
        if (not primary or len(members) != 1 or receipt["route_sha256"] != primary["route_sha256"]
                or receipt["source_revision"] != proposal["source_revision"]
                or receipt["evidence_sha256"] != store._improvement_evidence_sha256(proposal["evidence"])):
            raise ValueError
        prompts = {}
        for side in ("baseline", "candidate"):
            job = store.db.execute("SELECT prompt,policy_json,parent_job_id,session_id FROM jobs WHERE id=?",
                                   (receipt["jobs"][side],)).fetchone()
            if not job or job["parent_job_id"] or job["session_id"]:
                raise ValueError
            policy = json.loads(job["policy_json"])
            if (policy.get("workforce_corroboration") != {"proposal_id": proposal["id"], "trial_id": receipt["trial_id"], "side": side}
                    or policy.get("request_budget_id") != receipt["trial_id"] or policy.get("mode") != "FREE"
                    or policy.get("allow_paid") is not False or policy.get("tool_policy") != "deny"
                    or policy.get("specialist_tools") != [] or digest(policy["settings_binding"]) != receipt["route_sha256"]
                    or any(k in policy for k in ("swarm_tasks", "specialist_connection_id", "specialist_model",
                                                 "reviewed_workforce_knowledge")) or digest(job["prompt"]) != receipt["prompt_sha256"][side]):
                raise ValueError
            prompts[side] = job["prompt"]
        case = json.loads(prompts["baseline"].split("\n", 1)[1])["test_case"]
        if prompts != _trial_prompts(members[0]["prompt"], proposal["proposed_instruction"], case):
            raise ValueError
        binding = {k: receipt[k] for k in ("proposal_id", "source_revision", "evidence_sha256", "route_sha256", "prompt_sha256")}
        binding.update(request_limit=REQUEST_LIMIT, token_limit=TOKEN_LIMIT, output_limit=OUTPUT_LIMIT)
        if digest(binding) != receipt["review_sha256"]:
            raise ValueError
    except (KeyError, TypeError, ValueError, IndexError):
        raise ValueError("The saved corroboration binding changed.") from None


def corroboration_binding(store, proposal, primary):
    """Bind approval to every saved supplemental result, rating or retirement."""
    records = _events(store, proposal["id"])
    if not records:
        return None
    receipt = records["created"]
    if (receipt.get("proposal_id") != proposal["id"] or not isinstance(receipt.get("jobs"), dict)
            or set(receipt["jobs"]) != {"baseline", "candidate"}):
        raise ValueError("The corroboration receipt is invalid.")
    summary = _receipt_summary(store, receipt)
    snapshot = digest({k: summary[k] for k in ("trial_id", "review_sha256", "sides")})
    if "retired" in records:
        if records["retired"].get("snapshot_sha256") != snapshot:
            raise ValueError("Retired corroboration evidence changed.")
        return {"state": "retired", "snapshot_sha256": snapshot, "event_sha256": digest(records)}
    if receipt.get("primary_review_sha256") != primary["review_sha256"]:
        raise ValueError("The primary trial changed; retire corroboration before approving.")
    _verify_receipt(store, receipt, proposal)
    ratings = records.get("rated")
    if (not ratings or ratings.get("snapshot_sha256") != snapshot
            or not isinstance(ratings.get("ratings"), dict) or set(ratings["ratings"]) != {"baseline", "candidate"}
            or any(type(n) is not int or not 1 <= n <= 5 for n in ratings["ratings"].values())
            or any(s["state"] != "completed" or not s["result_sha256"] or s["reported_tokens"] is None
                   for s in summary["sides"].values())):
        raise ValueError("Rate or explicitly retire the corroboration before approving.")
    from .workforce_corroboration_rating import corroboration_rating_history
    history = corroboration_rating_history(store, proposal["id"], ratings)
    result = {"state": "rated", "snapshot_sha256": snapshot, "ratings": history["ratings"],
            "measurements": {side: {k: s[k] for k in ("duration_seconds", "reported_tokens")}
                             for side, s in summary["sides"].items()}, "event_sha256": digest(records)}
    if history["corrections"]:
        result["rating_history_sha256"] = history["sha256"]
    return result


def validate_corroboration_job(service, row, effective):
    from .workforce_trial import _hash
    policy = json.loads(row.get("policy_json") or "{}")
    item = policy.get("workforce_corroboration")
    if (not isinstance(item, dict) or set(item) != {"proposal_id", "trial_id", "side"}
            or item["side"] not in {"baseline", "candidate"} or row.get("parent_job_id") or row.get("session_id")
            or policy.get("request_budget_id") != item["trial_id"] or policy.get("specialist_tools") != []
            or any(k in policy for k in ("swarm_tasks", "specialist_connection_id", "specialist_model",
                                         "reviewed_workforce_knowledge"))
            or effective.mode != "FREE" or effective.allow_paid or effective.tool_policy != "deny"):
        raise ValueError("Corroboration execution policy is invalid.")
    records = _events(service.store, item["proposal_id"])
    receipt = records.get("created")
    if (not receipt or "retired" in records or receipt.get("trial_id") != item["trial_id"]
            or receipt["jobs"].get(item["side"]) != row["id"]
            or receipt["prompt_sha256"].get(item["side"]) != _hash(row["prompt"])):
        raise ValueError("Corroboration job binding changed.")
    try:
        case = json.loads(row["prompt"].split("\n", 1)[1])["test_case"]
    except (KeyError, TypeError, ValueError, IndexError):
        raise ValueError("Corroboration case is invalid.") from None
    _, binding, _ = _plan(service, item["proposal_id"], case)
    if (binding["primary_review_sha256"] != receipt["primary_review_sha256"]
            or binding["plan_sha256"] != receipt["review_sha256"]
            or (effective.provider, effective.model) != (receipt["provider"], receipt["model"])):
        raise ValueError("Corroboration evidence or route changed.")


def workforce_corroboration(service, ident, body):
    from .workforce_trial import REQUEST_LIMIT, TOKEN_LIMIT
    from .store import _LEARNING_SECRET_MARKERS
    from .task_service import _task_policy
    from .goal_allowance_review import _quiescent_worker
    from dataclasses import replace

    if not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f-]{36}", ident) or not isinstance(body, dict):
        raise ValueError("Invalid corroboration request.")
    action = body.get("action")
    if action in ("rating_correction_preview", "rating_correction_save"):
        from .workforce_corroboration_rating import correct_corroboration_rating
        return correct_corroboration_rating(service, ident, body)
    fields = {
        "status": {"action"}, "preview": {"action", "test_case"},
        "start": {"action", "test_case", "review_sha256", "confirmed"},
        "review": {"action"}, "rate": {"action", "snapshot_sha256", "ratings", "confirmed"},
        "retire_preview": {"action"}, "retire": {"action", "snapshot_sha256", "confirmed"},
    }
    if (not isinstance(action, str) or action not in fields or set(body) != fields[action]
            or "confirmed" in body and body["confirmed"] is not True
            or any(not isinstance(body[k], str) or not re.fullmatch(r"[0-9a-f]{64}", body[k])
                   for k in ("review_sha256", "snapshot_sha256") if k in body)):
        raise ValueError("Explicit corroboration review is required.")
    store = service.store
    if action == "start":
        with store._lock, store.db:
            store.db.execute("BEGIN IMMEDIATE")
            if _events(store, ident):
                raise ValueError("A corroboration already exists for this proposal.")
            plan, binding, public = _plan(service, ident, body["test_case"])
            if body["review_sha256"] != public["review_sha256"]:
                raise ValueError("The corroboration plan changed; preview it again.")
            settings = service.settings_provider()
            from .task_service import _settings_binding
            if digest(_settings_binding(settings)) != plan["route_sha256"]:
                raise ValueError("The reviewed route changed.")
            policy = _task_policy(replace(settings, mode="FREE", allow_paid=False, tool_policy="deny"))
            trial, now = str(uuid.uuid4()), time.time()
            jobs = {side: str(uuid.uuid4()) for side in ("baseline", "candidate")}
            receipt = {k: plan[k] for k in ("proposal_id", "source_revision", "evidence_sha256",
                       "route_sha256", "prompt_sha256", "review_sha256", "provider", "model")}
            receipt.update(trial_id=trial, jobs=jobs, primary_review_sha256=binding["primary_review_sha256"])
            store.db.execute("INSERT INTO request_budgets(id,limit_count,used,created) VALUES (?,?,0,?)",
                             (trial, REQUEST_LIMIT, now))
            store.db.execute("INSERT INTO token_budgets(id,limit_count,created) VALUES (?,?,?)", (trial, TOKEN_LIMIT, now))
            for side, job in jobs.items():
                job_policy = policy | {"request_budget_id": trial, "specialist_tools": [],
                    "workforce_corroboration": {"proposal_id": ident, "trial_id": trial, "side": side}}
                store.db.execute("INSERT INTO jobs(id,prompt,state,created,updated,priority,policy_json) VALUES (?,?,'queued',?,?,0,?)",
                                 (job, plan["prompts"][side], now, now, json.dumps(job_policy, sort_keys=True)))
            store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'workforce_corroboration_created',?,?)",
                             (ident, json.dumps(receipt, sort_keys=True), now))
        service.start()
        service._wake.set()
        return {"trial_id": trial, "state": "queued"}
    if action == "preview":
        with store._lock:
            if _events(store, ident):
                raise ValueError("A corroboration already exists for this proposal.")
            return _plan(service, ident, body["test_case"])[2]

    # Exclude local worker dispatch when recording a terminal review.
    from contextlib import nullcontext
    fence = _quiescent_worker(service) if action in {"rate", "retire"} else nullcontext()
    with fence, store._lock:
        store.db.execute("BEGIN IMMEDIATE" if action in {"rate", "retire"} else "BEGIN")
        try:
            records = _events(store, ident)
            receipt = records.get("created")
            if not receipt:
                if action != "status":
                    raise ValueError("No corroboration is available.")
                result = {"state": "none"}
            else:
                summary = _receipt_summary(store, receipt)
                snapshot = digest({k: summary[k] for k in ("trial_id", "review_sha256", "sides")})
                settled = all(s["state"] in {"completed", "failed", "cancelled"} for s in summary["sides"].values())
                complete = all(s["state"] == "completed" and s["result_sha256"] and s["reported_tokens"] is not None
                               for s in summary["sides"].values())
                state = "retired" if "retired" in records else "rated" if "rated" in records else "settled" if settled else "running"
                can_retire = False
                if settled and state in {"settled", "rated"}:
                    try:
                        proposal, primary = _primary(store, ident)
                        _verify_receipt(store, receipt, proposal)
                        current_primary = receipt["primary_review_sha256"] == primary["review_sha256"]
                    except (ValueError, KeyError, TypeError):
                        current_primary = False
                    can_retire = (not complete or not current_primary
                                  or state == "rated" and records["rated"].get("snapshot_sha256") != snapshot)
                result = {"state": state, "summary": summary, "snapshot_sha256": snapshot,
                          "ratings": records.get("rated", {}).get("ratings"), "can_retire": can_retire}
                if "rated" in records:
                    from .workforce_corroboration_rating import corroboration_rating_history
                    history = corroboration_rating_history(store, ident, records["rated"])
                    result.update(ratings=history["ratings"], rating_corrections=history["corrections"])
                if action in {"review", "rate"}:
                    if state not in ({"settled", "rated"} if action == "review" else {"settled"}) or not complete:
                        raise ValueError("Both completed results and reported usage are required.")
                    if state == "rated" and records["rated"].get("snapshot_sha256") != snapshot:
                        raise ValueError("Rated corroboration evidence changed.")
                    proposal, primary = _primary(store, ident)
                    if proposal["state"] != "pending" or receipt["primary_review_sha256"] != primary["review_sha256"]:
                        raise ValueError("The primary trial or proposal changed.")
                    if action == "review":
                        results = {}
                        for side, job in receipt["jobs"].items():
                            row = store.db.execute("SELECT result FROM jobs WHERE id=?", (job,)).fetchone()
                            value = row["result"] if row else None
                            if not isinstance(value, str) or len(value) > 4000 or _LEARNING_SECRET_MARKERS.search(value):
                                raise ValueError("A corroboration result cannot be safely displayed.")
                            results[side] = value
                        result["results"] = results
                    else:
                        ratings = body["ratings"]
                        if (not isinstance(ratings, dict) or set(ratings) != {"baseline", "candidate"}
                                or any(type(v) is not int or not 1 <= v <= 5 for v in ratings.values())
                                or body["snapshot_sha256"] != snapshot):
                            raise ValueError("Review both exact results and provide quality ratings.")
                        store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'workforce_corroboration_rated',?,?)",
                                         (ident, json.dumps({"snapshot_sha256": snapshot, "ratings": ratings}, sort_keys=True), time.time()))
                        result.update(state="rated", ratings=ratings)
                if action in {"retire_preview", "retire"}:
                    if not can_retire or any(job in service._inflight for job in receipt["jobs"].values()):
                        raise ValueError("Only settled, incomplete or superseded corroboration can be retired.")
                    proposal = store.workforce_improvement_proposal(ident)
                    if not proposal or proposal["state"] != "pending":
                        raise ValueError("Only a pending proposal can retire corroboration.")
                    if action == "retire":
                        if body["snapshot_sha256"] != snapshot:
                            raise ValueError("Corroboration changed; review retirement again.")
                        store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'workforce_corroboration_retired',?,?)",
                                         (ident, json.dumps({"snapshot_sha256": snapshot}, sort_keys=True), time.time()))
                        result["state"] = "retired"
            store.db.commit()
        except Exception:
            store.db.rollback()
            raise
    return result
