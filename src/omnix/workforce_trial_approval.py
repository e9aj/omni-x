"""Bind an optional controlled evaluation to a separate owner approval."""
import json
import re

from .workforce_trial_history import digest, lineage


def _observed_tradeoffs(summary):
    """Fixed review categories from the exact measured trial snapshot."""
    ratings = summary["ratings"]["ratings"]
    baseline, candidate = (summary["sides"][side] for side in ("baseline", "candidate"))
    result = []
    if ratings["candidate"] < ratings["baseline"]:
        result.append("quality")
    for field, category in (("duration_seconds", "duration"), ("reported_tokens", "tokens")):
        before, after = baseline[field], candidate[field]
        if type(before) in (int, float) and type(after) in (int, float) and after > before:
            result.append(category)
    return result


def trial_approval_review(store, proposal, *, include_corroboration=True):
    """Return a metadata-only current binding, or None when no active trial exists."""
    from .workforce_trial import _hash, _summarise_receipt, _trial_prompts

    _, receipt, _ = lineage(store, proposal["id"])
    if receipt is None:
        return None
    if (receipt.get("source_revision") != proposal["source_revision"]
            or receipt.get("evidence_sha256") != store._improvement_evidence_sha256(proposal["evidence"])):
        raise ValueError("Trial evidence belongs to an older proposal; review a fresh proposal")
    source = store.goal_workforce_version(proposal["workforce_id"], proposal["source_revision"])
    members = [item for item in (source or {}).get("tasks", []) if isinstance(item, dict)
               and item.get("agent_id") == proposal["agent_id"] and item.get("role") == proposal["agent_role"]]
    if len(members) != 1 or not isinstance(members[0].get("prompt"), str):
        raise ValueError("The exact trial source is unavailable")
    prompts = {}
    for side, job_id in receipt["jobs"].items():
        row = store.db.execute("SELECT prompt FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row or _hash(row["prompt"]) != receipt["prompt_sha256"].get(side):
            raise ValueError("Trial job binding changed; owner review is required")
        prompts[side] = row["prompt"]
    try:
        case = json.loads(prompts["baseline"].split("\n", 1)[1])["test_case"]
        expected = _trial_prompts(members[0]["prompt"], proposal["proposed_instruction"], case)
    except (KeyError, IndexError, TypeError, ValueError):
        raise ValueError("Trial instruction binding is invalid") from None
    if prompts != expected:
        raise ValueError("Trial instructions changed; owner review is required")
    summary = _summarise_receipt(store, receipt)
    ratings = summary.get("ratings")
    if (not isinstance(ratings, dict) or set(ratings) != {"snapshot_sha256", "ratings"}
            or not isinstance(ratings["ratings"], dict) or set(ratings["ratings"]) != {"baseline", "candidate"}
            or any(type(v) is not int or not 1 <= v <= 5 for v in ratings["ratings"].values())
            or any(s["state"] != "completed" or not s["result_sha256"] or s["reported_tokens"] is None
                   for s in summary["sides"].values())):
        raise ValueError("Complete and rate the controlled trial before approving this proposal")
    snapshot = _hash({key: summary[key] for key in ("trial_id", "review_sha256", "sides")})
    if ratings["snapshot_sha256"] != snapshot:
        raise ValueError("Trial results or usage changed after rating; owner review is required")
    binding = {"proposal_id": proposal["id"], "source_revision": proposal["source_revision"],
               "evidence_sha256": receipt["evidence_sha256"], "trial_id": receipt["trial_id"],
               "snapshot_sha256": snapshot, "ratings": ratings["ratings"]}
    from .workforce_trial_rating_review import rating_history
    history = rating_history(store, receipt["trial_id"])
    if history and history["corrections"]:
        # Bind the correction chain even if ratings return to their original values.
        binding["rating_event_sha256"] = history["sha256"]
    # The snapshot digest already binds timings, token usage and ratings.
    # Keeping the historical binding stable preserves applied trial history.
    measurements = {side: {key: summary["sides"][side][key] for key in ("duration_seconds", "reported_tokens")}
                    for side in ("baseline", "candidate")}
    tradeoffs = _observed_tradeoffs(summary)
    result = binding | {"review_sha256": digest(binding), "observed_tradeoffs": tradeoffs,
                        "measurements": measurements}
    if include_corroboration:
        from .workforce_corroboration import corroboration_binding
        extra = corroboration_binding(store, proposal, result)
        if extra:
            result["corroboration"] = extra
            result["review_sha256"] = digest([binding, extra])
            if extra["state"] == "rated":
                ratings = extra["ratings"]
                before, after = (extra["measurements"][side] for side in ("baseline", "candidate"))
                additional = set()
                if ratings["candidate"] < ratings["baseline"]:
                    additional.add("quality")
                for field, category in (("duration_seconds", "duration"), ("reported_tokens", "tokens")):
                    if before[field] is not None and after[field] is not None and after[field] > before[field]:
                        additional.add(category)
                result["observed_tradeoffs"] = [t for t in ("quality", "duration", "tokens") if t in set(tradeoffs) | additional]
    return result


def validate_applied_trial_binding(store, proposal):
    """An approval cannot outlive the evidence it explicitly reviewed."""
    current = trial_approval_review(store, proposal)
    if current is None:
        return
    rows = store.db.execute("""SELECT detail FROM events WHERE task_id=?
        AND kind IN ('workforce_improvement_approved','workforce_improvement_withdrawn',
                     'workforce_improvement_refreshed') ORDER BY id DESC LIMIT 1""",
                            (proposal["id"],)).fetchall()
    try:
        detail = json.loads(rows[0]["detail"]) if rows else {}
    except (TypeError, ValueError):
        detail = {}
    if detail.get("trial_review_sha256") != current["review_sha256"]:
        raise ValueError("Approved trial evidence changed or was not reviewed; refresh approval before applying")
    if proposal["state"] == "approved" and current["observed_tradeoffs"] != detail.get("trial_tradeoff_acknowledgements", []):
        raise ValueError("Trial tradeoffs were not acknowledged; refresh approval before applying")


def review_or_approve_trial(store, ident, body):
    from .workforce_trial import _hash
    from .store import _LEARNING_SECRET_MARKERS

    action = body.get("action") if isinstance(body, dict) else None
    if (action == "approval_preview" and set(body) != {"action"}
            or action == "approve" and (set(body) not in ({"action", "review_sha256", "confirmed"},
                                                         {"action", "review_sha256", "confirmed", "acknowledged_tradeoffs"})
                or body["confirmed"] is not True or not isinstance(body["review_sha256"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", body["review_sha256"]))
            or action not in {"approval_preview", "approve"}):
        raise ValueError("Explicit controlled trial approval is required")
    with store._lock:
        proposal = store.workforce_improvement_proposal(ident)
        if not proposal or proposal["state"] != "pending":
            raise ValueError("The proposal is no longer pending")
        review = trial_approval_review(store, proposal)
        if not review or store._current_improvement_evidence(proposal) != proposal["evidence"]:
            raise ValueError("The proposal or trial evidence changed; review again")
        if action == "approve":
            if body["review_sha256"] != review["review_sha256"]:
                raise ValueError("The controlled trial review changed")
            if body.get("acknowledged_tradeoffs", []) != review["observed_tradeoffs"]:
                raise ValueError("Acknowledge each observed trial tradeoff before approving")
            result = store.decide_workforce_improvement_proposal(
                ident, "approved", review["evidence_sha256"], trial_review_sha256=review["review_sha256"],
                trial_tradeoff_acknowledgements=review["observed_tradeoffs"])
            return {"state": result["state"]}
        _, receipt, _ = lineage(store, ident)
        results = {}
        for side, job_id in receipt["jobs"].items():
            row = store.db.execute("SELECT result FROM jobs WHERE id=?", (job_id,)).fetchone()
            value = row["result"] if row else None
            if not isinstance(value, str) or len(value) > 4000 or _LEARNING_SECRET_MARKERS.search(value):
                raise ValueError("A trial result cannot be safely displayed")
            results[side] = value
        return {"review": review, "results": results}
