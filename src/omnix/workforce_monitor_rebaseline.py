"""Owner-reviewed, rating-only rebaselines for observational monitoring.

The original proposal evidence and approval are never rewritten. Only the same
source cohort and exact saved applied definition can be reviewed here.
"""
import hashlib
import json
import re
import time

from .workforce_applied_monitor import applied_monitor_comparison

KIND = "workforce_monitor_rebaseline"
_RATING_FIELDS = {"average_user_rating", "rating_count", "rating_corrections_sha256"}


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def _rating_only(previous, current):
    if not isinstance(previous, dict) or not isinstance(current, dict):
        return False
    return (previous != current and isinstance(previous.get("sampled_task_ids_sha256"), str)
            and bool(re.fullmatch(r"[0-9a-f]{64}", previous["sampled_task_ids_sha256"]))
            and {k: v for k, v in previous.items() if k not in _RATING_FIELDS}
            == {k: v for k, v in current.items() if k not in _RATING_FIELDS})


def _last_review(store, proposal):
    row = store.db.execute("SELECT id,detail FROM events WHERE task_id=? AND kind=? ORDER BY id DESC LIMIT 1",
                           (proposal["id"], KIND)).fetchone()
    if not row:
        return None
    try:
        review = json.loads(row["detail"])
        fields = {"proposal_id", "workforce_id", "source_revision",
                "applied_revision", "original_evidence_sha256", "previous_evidence", "previous_evidence_sha256", "previous_event_id",
                "current_evidence", "current_evidence_sha256", "signal_still_qualifies", "review_sha256"}
        if (not isinstance(review, dict) or set(review) not in (fields, fields | {"restored_revision"})
                or review["proposal_id"] != proposal["id"] or review["workforce_id"] != proposal["workforce_id"]
                or review["source_revision"] != proposal["source_revision"]
                or review["applied_revision"] != proposal["applied_revision"]
                or review["original_evidence_sha256"] != _sha(proposal["evidence"])
                or review["previous_evidence_sha256"] != _sha(review["previous_evidence"])
                or (review["previous_event_id"] is not None and
                    (type(review["previous_event_id"]) is not int or not 0 < review["previous_event_id"] < row["id"]))
                or review["current_evidence_sha256"] != _sha(review["current_evidence"])
                or type(review["signal_still_qualifies"]) is not bool
                or not _rating_only(proposal["evidence"], review["current_evidence"])
                or review["review_sha256"] != _sha({k: v for k, v in review.items() if k != "review_sha256"})):
            raise ValueError
        if "restored_revision" in review:
            from .workforce_restored_monitor import recorded_restored_revision
            if (not review["restored_revision"]
                    or review["restored_revision"] != recorded_restored_revision(store.db, proposal)):
                raise ValueError
    except (ValueError, TypeError, KeyError):
        raise ValueError("The saved monitoring rebaseline is invalid.") from None
    return {"event_id": row["id"], "review": review}


def monitoring_baseline_evidence(store, proposal):
    """Return only the exact original or explicitly reviewed monitoring evidence."""
    latest = _last_review(store, proposal) if proposal.get("state") in {"applied", "rolled_back"} else None
    if not latest:
        return proposal["evidence"] if store._exact_improvement_evidence(proposal) == proposal["evidence"] else None
    current = store._exact_improvement_evidence(proposal, require_signal=False)
    return current if current == latest["review"]["current_evidence"] else None


def monitoring_baseline_current(store, proposal):
    return monitoring_baseline_evidence(store, proposal) is not None


def monitoring_baseline_summary(store, proposal, current):
    latest = _last_review(store, proposal) if proposal.get("state") in {"applied", "rolled_back"} else None
    if not latest:
        return None
    review = latest["review"]
    return {"event_id": latest["event_id"], "original_evidence_sha256": review["original_evidence_sha256"],
            "reviewed_evidence_sha256": review["current_evidence_sha256"],
            "review_sha256": review["review_sha256"], "signal_still_qualifies": review["signal_still_qualifies"],
            "current": current}


def monitor_rebaseline(store, ident, body=None):
    if not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f-]{36}", ident):
        raise ValueError("Invalid monitoring proposal identifier.")
    if body is not None and (not isinstance(body, dict) or set(body) != {"review_sha256", "confirmed"}
            or body["confirmed"] is not True or not isinstance(body["review_sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", body["review_sha256"])):
        raise ValueError("An exact confirmed monitoring review is required.")
    with store._lock:
        db = store.db
        db.execute("BEGIN IMMEDIATE" if body is not None else "BEGIN")
        try:
            proposal = store.workforce_improvement_proposal(ident)
            if not proposal or proposal["state"] not in {"applied", "rolled_back"}:
                raise ValueError("An applied or rolled-back proposal is required.")
            team = db.execute("SELECT name,definition_json FROM workforce WHERE id=?", (proposal["workforce_id"],)).fetchone()
            monitor = applied_monitor_comparison(db, proposal, True)
            if not monitor or monitor["status"] != "observational":
                raise ValueError("The exact applied definition could not be verified.")
            restored = None
            if proposal["state"] == "rolled_back":
                from .workforce_restored_monitor import recorded_restored_revision
                restored = recorded_restored_revision(db, proposal)
                if not restored:
                    raise ValueError("The recorded restored definition could not be verified.")
            if not team or store._workforce_revision(team["name"], team["definition_json"]) != (restored or proposal["applied_revision"]):
                raise ValueError("The monitored Workforce revision is no longer current.")
            latest = _last_review(store, proposal)
            previous = latest["review"]["current_evidence"] if latest else proposal["evidence"]
            current = store._exact_improvement_evidence(proposal, require_signal=False)
            if not _rating_only(previous, current) or not _rating_only(proposal["evidence"], current):
                raise ValueError("Only changed ratings on the original exact cohort can be rebaselined.")
            review = {"proposal_id": ident, "workforce_id": proposal["workforce_id"],
                      "source_revision": proposal["source_revision"], "applied_revision": proposal["applied_revision"],
                      "original_evidence_sha256": _sha(proposal["evidence"]),
                      "previous_evidence": previous, "previous_evidence_sha256": _sha(previous),
                      "previous_event_id": latest["event_id"] if latest else None,
                      "current_evidence": current, "current_evidence_sha256": _sha(current),
                      "signal_still_qualifies": store._exact_improvement_evidence(proposal) is not None}
            if restored:
                review["restored_revision"] = restored
            review["review_sha256"] = _sha(review)
            if body is not None:
                if body["review_sha256"] != review["review_sha256"]:
                    raise ValueError("Monitoring evidence changed; review it again.")
                db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,?,?,?)",
                           (ident, KIND, json.dumps(review, sort_keys=True), time.time()))
            db.commit()
        except Exception:
            db.rollback()
            raise
    return {"review": review, "recorded": body is not None, "policy_changed": False}
