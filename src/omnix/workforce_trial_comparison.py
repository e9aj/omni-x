"""Read-only comparison of one exact, rated controlled trial."""
import math

from .workforce_trial_history import digest, lineage


def _token_breakdown(store, receipt, summary):
    """Expose provider-reported input/output counts only for the verified usage total."""
    result = {}
    for side, job_id in receipt["jobs"].items():
        total = summary["sides"][side]["reported_tokens"]
        links = store.db.execute("SELECT detail FROM events WHERE task_id=? AND kind='workforce_trial_runtime_task' LIMIT 2", (job_id,)).fetchall()
        rows = store.db.execute("SELECT provider,model,input_tokens,output_tokens FROM usage WHERE task_id=?",
                                (links[0]["detail"],)).fetchall() if len(links) == 1 and total is not None else []
        valid = bool(rows and all((r["provider"], r["model"]) == (receipt["provider"], receipt["model"])
                                  and type(r["input_tokens"]) is int and type(r["output_tokens"]) is int
                                  and r["input_tokens"] >= 0 and r["output_tokens"] >= 0 for r in rows))
        counts = {"input": sum(r["input_tokens"] for r in rows), "output": sum(r["output_tokens"] for r in rows)} if valid else None
        result[side] = counts if counts and sum(counts.values()) == total else None
    return result


def trial_comparison(store, ident):
    from .workforce_trial import _summarise_receipt
    from .workforce_trial_approval import trial_approval_review

    with store._lock:
        # A read transaction keeps ratings, usage and proposal on the same snapshot.
        store.db.execute("BEGIN")
        try:
            proposal = store.workforce_improvement_proposal(ident)
            if not proposal or proposal["state"] not in {"pending", "approved", "applied"}:
                raise ValueError("The proposal evidence is no longer current.")
            applied_revision = None
            if proposal["state"] == "applied":
                from .workforce_applied_monitor import applied_monitor_comparison
                from .workforce_monitor_rebaseline import monitoring_baseline_current
                from .workforce_trial_approval import validate_applied_trial_binding

                team = store.db.execute("SELECT name,definition_json FROM workforce WHERE id=?",
                                        (proposal["workforce_id"],)).fetchone()
                applied_revision = proposal["applied_revision"]
                if (not team or store._workforce_revision(team["name"], team["definition_json"]) != applied_revision
                        or not monitoring_baseline_current(store, proposal)):
                    raise ValueError("The applied revision or monitoring baseline changed.")
                monitor = applied_monitor_comparison(store.db, proposal, True)
                if not monitor or monitor["status"] != "observational":
                    raise ValueError("The applied definition could not be verified.")
                validate_applied_trial_binding(store, proposal)
            elif store._current_improvement_evidence(proposal) != proposal["evidence"]:
                raise ValueError("The proposal evidence is no longer current.")
            binding = trial_approval_review(store, proposal)
            _, receipt, _ = lineage(store, ident)
            if not binding or not receipt:
                raise ValueError("A completed, rated trial is required.")
            summary = _summarise_receipt(store, receipt)
            metrics = {}
            for side in ("baseline", "candidate"):
                measurement = summary["sides"][side]
                elapsed = measurement["duration_seconds"]
                if elapsed is not None and (not isinstance(elapsed, (int, float))
                                            or not math.isfinite(elapsed) or elapsed < 0):
                    elapsed = None
                metrics[side] = {"quality": binding["ratings"][side], "duration_seconds": elapsed,
                                 "reported_tokens": measurement["reported_tokens"]}

            def delta(field):
                before, after = (metrics[side][field] for side in ("baseline", "candidate"))
                return None if before is None or after is None else after - before

            comparison = {"proposal_id": ident, "trial_id": binding["trial_id"],
                          "snapshot_sha256": binding["snapshot_sha256"],
                          "approval_review_sha256": binding["review_sha256"], "metrics": metrics,
                          "candidate_minus_source": {field: delta(field) for field in
                                                     ("quality", "duration_seconds", "reported_tokens")},
                          "provenance": "one_controlled_case_owner_ratings_job_elapsed_provider_reported_usage"}
            comparison["token_breakdown"] = _token_breakdown(store, receipt, summary)
            if applied_revision:
                comparison["applied_revision"] = applied_revision
            comparison["comparison_sha256"] = digest(comparison)
            store.db.commit()
        except Exception:
            store.db.rollback()
            raise
    return comparison
