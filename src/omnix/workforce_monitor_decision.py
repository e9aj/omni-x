"""Explicit owner dispositions for an exact observed Workforce revision."""
import hashlib
import json
import math
import re
import time

from .workforce_applied_monitor import applied_monitor_comparison

REASONS = {
    "continue_observation": {"insufficient_evidence", "acceptable_tradeoff"},
    "request_rollback_review": {"quality_concern", "reliability_concern", "resource_concern"},
}
KIND = "workforce_monitor_decision"


def requested_rollback_review(store, ident):
    """Bind an explicit owner request to current matched evidence, inside a transaction.

    This is a review capability only. It never restores a team or executes work.
    """
    if not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f-]{36}", ident):
        return None
    db = store.db
    proposal = store.workforce_improvement_proposal(ident)
    if not proposal or proposal["state"] != "applied":
        return None
    team = db.execute("SELECT name,definition_json FROM workforce WHERE id=?", (proposal["workforce_id"],)).fetchone()
    from .workforce_monitor_rebaseline import monitoring_baseline_current
    if (not team or store._workforce_revision(team["name"], team["definition_json"]) != proposal["applied_revision"]
            or not monitoring_baseline_current(store, proposal)):
        return None
    event = db.execute("SELECT id,detail FROM events WHERE task_id=? AND kind=? ORDER BY id DESC LIMIT 1",
                       (ident, KIND)).fetchone()
    if not event:
        return None
    try:
        detail = json.loads(event["detail"])
        saved = detail["snapshot"]
        if (set(detail) != {"decision", "reason", "snapshot"} or detail["decision"] != "request_rollback_review"
                or detail["reason"] not in REASONS["request_rollback_review"]
                or not _valid_snapshot(saved, ident, proposal["workforce_id"])
                or saved["revision"] != proposal["applied_revision"] or saved["source_revision"] != proposal["source_revision"]):
            return None
        monitor = applied_monitor_comparison(db, proposal, True)
        if (not monitor or monitor["status"] != "observational" or not monitor["matched"]
                or monitor["matched"]["status"] != "matched" or monitor["matched"] != saved["matched"]):
            return None
        review = {"proposal_id": ident, "workforce_id": proposal["workforce_id"],
                  "source_revision": proposal["source_revision"], "applied_revision": proposal["applied_revision"],
                  "decision_id": event["id"], "decision_reason": detail["reason"],
                  "matched_review_sha256": saved["matched"]["review_sha256"]}
        review["review_sha256"] = _sha(review)
        return review
    except (ValueError, TypeError, KeyError):
        return None


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def _valid_snapshot(snapshot, ident, team_id):
    def digest(value):
        return isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f]{64}", value))
    def count(value, maximum):
        return type(value) is int and 0 <= value <= maximum
    def number(value, maximum, signed=False):
        return value is None or (type(value) in (int, float) and math.isfinite(value)
                                 and (-maximum if signed else 0) <= value <= maximum)
    if not isinstance(snapshot, dict) or set(snapshot) != {
            "proposal_id", "workforce_id", "revision", "source_revision", "matched",
            "last_decision_id", "snapshot_sha256"}:
        return False
    if (snapshot["proposal_id"] != ident or snapshot["workforce_id"] != team_id
            or not all(digest(snapshot[k]) for k in ("revision", "source_revision", "snapshot_sha256"))
            or snapshot["last_decision_id"] is not None and not count(snapshot["last_decision_id"], 2**53 - 1)):
        return False
    m = snapshot["matched"]
    if (not isinstance(m, dict) or set(m) != {"status", "matched_per_side", "baseline_excluded", "candidate_excluded",
            "baseline", "candidate", "deltas", "sample_sha256", "review_sha256"}
            or m["status"] != "matched" or not count(m["matched_per_side"], 100) or m["matched_per_side"] < 3
            or not count(m["baseline_excluded"], 500) or not count(m["candidate_excluded"], 100)
            or not digest(m["sample_sha256"]) or not digest(m["review_sha256"])):
        return False
    for metrics in (m["baseline"], m["candidate"]):
        if (not isinstance(metrics, dict) or set(metrics) != {"settled_tasks", "failed_tasks", "rating_count",
                "average_user_rating", "duration_samples", "average_duration_seconds",
                "provider_reported_token_samples", "average_provider_reported_tokens"}
                or metrics["settled_tasks"] != m["matched_per_side"]
                or any(not count(metrics[k], m["matched_per_side"]) for k in
                       ("failed_tasks", "rating_count", "duration_samples", "provider_reported_token_samples"))
                or not number(metrics["average_user_rating"], 5)
                or not number(metrics["average_duration_seconds"], 1e12)
                or not number(metrics["average_provider_reported_tokens"], 1e12)):
            return False
    d = m["deltas"]
    return (isinstance(d, dict) and set(d) == {"failure_rate", "owner_rating", "duration_seconds", "provider_tokens"}
            and all(number(v, 1e12, signed=True) for v in d.values())
            and _sha({k: v for k, v in snapshot.items() if k != "snapshot_sha256"}) == snapshot["snapshot_sha256"])


def monitor_decision(store, ident, body=None, *, before=None):
    """Inspect or record a disposition. This never edits a team or executes a task."""
    if not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f-]{36}", ident):
        raise ValueError("Invalid monitoring proposal identifier.")
    if before is not None and (body is not None or type(before) is not int or not 0 < before <= 2**53 - 1):
        raise ValueError("Invalid monitoring history cursor.")
    if body is not None and (not isinstance(body, dict)
            or set(body) != {"snapshot_sha256", "decision", "reason", "confirmed"}
            or body["confirmed"] is not True or not isinstance(body["snapshot_sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", body["snapshot_sha256"])
            or not isinstance(body["decision"], str) or body["decision"] not in REASONS
            or not isinstance(body["reason"], str) or body["reason"] not in REASONS[body["decision"]]):
        raise ValueError("Invalid monitoring decision.")
    with store._lock:
        db = store.db
        db.execute("BEGIN IMMEDIATE" if body is not None else "BEGIN")
        try:
            proposal = store.workforce_improvement_proposal(ident)
            if not proposal or proposal["state"] not in {"applied", "rolled_back"}:
                raise ValueError("Only applied or rolled-back proposals can be monitored.")
            team = db.execute("SELECT name,definition_json FROM workforce WHERE id=?",
                              (proposal["workforce_id"],)).fetchone()
            if before is not None and not db.execute("SELECT 1 FROM events WHERE id=? AND task_id=? AND kind=?",
                                                     (before, ident, KIND)).fetchone():
                raise ValueError("Invalid monitoring history cursor.")
            events = db.execute("SELECT id,detail,created FROM events WHERE task_id=? AND kind=? "
                                "AND (? IS NULL OR id < ?) ORDER BY id DESC LIMIT 21",
                                (ident, KIND, before, before)).fetchall()
            history = []
            for event in events[:20]:
                try:
                    detail = json.loads(event["detail"])
                except (TypeError, ValueError):
                    raise ValueError("The monitoring decision history is invalid.") from None
                if (not isinstance(detail, dict) or set(detail) != {"decision", "reason", "snapshot"}
                        or not isinstance(detail["decision"], str) or detail["decision"] not in REASONS
                        or not isinstance(detail["reason"], str) or detail["reason"] not in REASONS[detail["decision"]]
                        or not isinstance(detail["snapshot"], dict)):
                    raise ValueError("The monitoring decision history is invalid.")
                if (not _valid_snapshot(detail["snapshot"], ident, proposal["workforce_id"])
                        or type(event["created"]) not in (int, float) or not math.isfinite(event["created"])
                        or event["created"] <= 0):
                    raise ValueError("The monitoring decision history is invalid.")
                history.append({"id": event["id"], "created": event["created"], **detail})
            cursor = history[-1]["id"] if len(events) > 20 else None
            if before is not None:
                db.commit()
                return {"recorded": False, "snapshot": None, "history": history,
                        "history_truncated": cursor is not None, "older_cursor": cursor, "policy_changed": False}
            current = (proposal["state"] == "applied" and team and
                       store._workforce_revision(team["name"], team["definition_json"]) == proposal["applied_revision"])
            from .workforce_monitor_rebaseline import monitoring_baseline_current
            baseline_current = current and monitoring_baseline_current(store, proposal)
            monitor = applied_monitor_comparison(db, proposal, baseline_current) if current else None
            if not monitor or monitor["status"] != "observational" or not monitor["matched"] or monitor["matched"]["status"] != "matched":
                if body is not None or not history:
                    raise ValueError("A current verified matched comparison is required before recording a decision.")
                db.commit()
                return {"recorded": False, "snapshot": None, "history": history,
                        "history_truncated": cursor is not None, "older_cursor": cursor, "policy_changed": False}
            snapshot = {"proposal_id": ident, "workforce_id": proposal["workforce_id"],
                        "revision": proposal["applied_revision"], "source_revision": proposal["source_revision"],
                        "matched": monitor["matched"], "last_decision_id": history[0]["id"] if history else None}
            snapshot["snapshot_sha256"] = _sha(snapshot)
            if not _valid_snapshot(snapshot, ident, proposal["workforce_id"]):
                raise ValueError("The matched monitoring evidence is invalid.")
            if body is not None:
                if body["snapshot_sha256"] != snapshot["snapshot_sha256"]:
                    raise ValueError("Monitoring evidence changed; review the current comparison.")
                if (history and history[0]["decision"] == body["decision"] and history[0]["reason"] == body["reason"]
                        and history[0]["snapshot"]["revision"] == snapshot["revision"]
                        and history[0]["snapshot"]["matched"]["review_sha256"] == snapshot["matched"]["review_sha256"]):
                    raise ValueError("This monitoring disposition is already recorded.")
                detail = {key: body[key] for key in ("decision", "reason")}
                detail["snapshot"] = snapshot
                db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,?,?,?)",
                           (ident, KIND, json.dumps(detail, sort_keys=True), time.time()))
            rollback_review = requested_rollback_review(store, ident) if body is None else None
            db.commit()
        except Exception:
            db.rollback()
            raise
    return {"recorded": body is not None, "snapshot": snapshot, "history": history, "rollback_review": rollback_review,
            "history_truncated": cursor is not None, "older_cursor": cursor, "policy_changed": False}
