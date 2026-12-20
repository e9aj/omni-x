"""Read-only comparison of one exact, rated controlled trial."""
import math

from .workforce_trial_history import digest, lineage


def trial_comparison(store, ident):
    from .workforce_trial import _summarise_receipt
    from .workforce_trial_approval import trial_approval_review

    with store._lock:
        # A read transaction keeps ratings, usage and proposal on the same snapshot.
        store.db.execute("BEGIN")
        try:
            proposal = store.workforce_improvement_proposal(ident)
            if (not proposal or proposal["state"] not in {"pending", "approved"}
                    or store._current_improvement_evidence(proposal) != proposal["evidence"]):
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
            comparison["comparison_sha256"] = digest(comparison)
            store.db.commit()
        except Exception:
            store.db.rollback()
            raise
    return comparison
