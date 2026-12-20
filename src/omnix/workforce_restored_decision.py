"""Owner dispositions for verified post-rollback observations. No policy changes."""
import json
import math
import re
import time

from .workforce_applied_monitor import applied_monitor_comparison
from .workforce_monitor_decision import _sha, _valid_snapshot
from .workforce_restored_monitor import restored_monitor_comparison

KIND = "workforce_restored_monitor_decision"
REASONS = {
    "continue_observation": {"monitor_more", "acceptable_tradeoff"},
    "close_followup": {"acceptable_outcome"},
    "request_fresh_review": {"quality_concern", "reliability_concern", "resource_concern"},
}


def _valid_detail(detail, ident, team_id):
    return (isinstance(detail, dict) and set(detail) == {"decision", "reason", "snapshot"}
            and isinstance(detail["decision"], str) and detail["decision"] in REASONS
            and isinstance(detail["reason"], str) and detail["reason"] in REASONS[detail["decision"]]
            and _valid_snapshot(detail["snapshot"], ident, team_id)
            and detail["snapshot"]["matched"]["baseline_excluded"] <= 100)


def restored_monitor_decision(store, ident, body=None, *, before=None):
    """Review exact current restored evidence, retaining prior decisions as history."""
    if not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f-]{36}", ident):
        raise ValueError("Invalid rollback monitoring identifier.")
    if before is not None and (body is not None or type(before) is not int or not 0 < before <= 2**53 - 1):
        raise ValueError("Invalid rollback monitoring cursor.")
    if body is not None and (not isinstance(body, dict)
            or set(body) != {"snapshot_sha256", "decision", "reason", "confirmed"}
            or body["confirmed"] is not True or not isinstance(body["snapshot_sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", body["snapshot_sha256"])
            or not isinstance(body["decision"], str) or body["decision"] not in REASONS
            or not isinstance(body["reason"], str) or body["reason"] not in REASONS[body["decision"]]):
        raise ValueError("Invalid rollback monitoring decision.")
    with store._lock:
        db = store.db
        db.execute("BEGIN IMMEDIATE" if body is not None else "BEGIN")
        try:
            proposal = store.workforce_improvement_proposal(ident)
            if not proposal or proposal["state"] != "rolled_back":
                raise ValueError("A recorded rollback is required.")
            if before is not None and not db.execute("SELECT 1 FROM events WHERE id=? AND task_id=? AND kind=?",
                                                     (before, ident, KIND)).fetchone():
                raise ValueError("Invalid rollback monitoring cursor.")
            rows = db.execute("SELECT id,detail,created FROM events WHERE task_id=? AND kind=? "
                              "AND (? IS NULL OR id < ?) ORDER BY id DESC LIMIT 21",
                              (ident, KIND, before, before)).fetchall()
            history = []
            for row in rows[:20]:
                try:
                    detail = json.loads(row["detail"])
                    valid = (_valid_detail(detail, ident, proposal["workforce_id"])
                             and type(row["created"]) in (int, float) and math.isfinite(row["created"])
                             and row["created"] > 0)
                except (TypeError, ValueError, KeyError):
                    valid = False
                if not valid:
                    raise ValueError("Rollback monitoring history is invalid.")
                history.append({"id": row["id"], "created": row["created"], **detail})
            cursor = history[-1]["id"] if len(rows) > 20 else None
            snapshot = None
            if before is None:
                team = db.execute("SELECT name,definition_json FROM workforce WHERE id=?",
                                  (proposal["workforce_id"],)).fetchone()
                from .workforce_monitor_rebaseline import monitoring_baseline_current
                baseline_current = monitoring_baseline_current(store, proposal)
                applied = applied_monitor_comparison(db, proposal, baseline_current)
                restored = restored_monitor_comparison(db, proposal, applied)
                if (team and restored and restored["status"] == "observational"
                        and store._workforce_revision(team["name"], team["definition_json"]) == restored["restored_revision"]
                        and restored["matched"] and restored["matched"]["status"] == "matched"):
                    snapshot = {"proposal_id": ident, "workforce_id": proposal["workforce_id"],
                                "revision": restored["restored_revision"], "source_revision": restored["applied_revision"],
                                "matched": restored["matched"], "last_decision_id": history[0]["id"] if history else None}
                    snapshot["snapshot_sha256"] = _sha(snapshot)
                    if not _valid_snapshot(snapshot, ident, proposal["workforce_id"]):
                        raise ValueError("Rollback monitoring evidence is invalid.")
            if body is not None:
                if not snapshot or snapshot["snapshot_sha256"] != body["snapshot_sha256"]:
                    raise ValueError("Rollback monitoring evidence changed; review the current comparison.")
                if (history and history[0]["decision"] == body["decision"] and history[0]["reason"] == body["reason"]
                        and history[0]["snapshot"]["matched"]["review_sha256"] == snapshot["matched"]["review_sha256"]):
                    raise ValueError("This rollback monitoring disposition is already recorded.")
                detail = {"decision": body["decision"], "reason": body["reason"], "snapshot": snapshot}
                db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,?,?,?)",
                           (ident, KIND, json.dumps(detail, sort_keys=True), time.time()))
            db.commit()
        except Exception:
            db.rollback()
            raise
    return {"recorded": body is not None, "snapshot": snapshot, "history": history,
            "history_truncated": cursor is not None, "older_cursor": cursor, "policy_changed": False}
