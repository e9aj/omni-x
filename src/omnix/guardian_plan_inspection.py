"""Explicit, read-only inspection of a saved remediation plan revision."""
import json
import math

from .security_assessments import validate_remediation


def inspect_plan_revision(store, assessment_id, finding_id, body):
    if (not isinstance(body, dict) or set(body) != {"expected_updated", "event_id"}
            or type(body["event_id"]) is not int or not 0 < body["event_id"] < 2**53
            or type(body["expected_updated"]) not in (int, float)
            or not 0 < body["expected_updated"] <= 253402300799
            or not math.isfinite(body["expected_updated"])):
        raise ValueError("Invalid remediation inspection request.")
    with store._lock:
        db = store.db
        db.execute("BEGIN")
        try:
            finding = db.execute("SELECT updated FROM security_assessment_findings WHERE assessment_id=? AND id=?",
                                 (assessment_id, finding_id)).fetchone()
            if not finding or finding["updated"] != body["expected_updated"]:
                raise ValueError("The finding changed. Refresh before inspecting its history.")
            event = db.execute("""SELECT detail,created FROM security_assessment_events WHERE assessment_id=?
                AND finding_id=? AND id=? AND kind='finding_remediation_updated'""",
                (assessment_id, finding_id, body["event_id"])).fetchone()
            if not event or type(event["created"]) not in (int, float) or not 0 < event["created"] <= 253402300799:
                raise ValueError("The saved remediation revision is unavailable.")
            try:
                detail = json.loads(event["detail"])
                fields = {"owner", "due_date", "plan", "verification_note"}
                if not isinstance(detail, dict) or set(detail) not in (fields, fields | {"due_change_reason"}):
                    raise ValueError
                clean = validate_remediation(detail | {"expected_updated": finding["updated"]})
            except (TypeError, ValueError):
                raise ValueError("The saved remediation revision cannot be safely displayed.") from None
            next_event = db.execute("""SELECT id FROM security_assessment_events WHERE assessment_id=?
                AND finding_id=? AND kind='finding_remediation_updated' AND id>? ORDER BY id LIMIT 1""",
                (assessment_id, finding_id, body["event_id"])).fetchone()
            approval = db.execute("""SELECT id FROM security_assessment_events WHERE assessment_id=?
                AND finding_id=? AND kind='finding_state_changed' AND detail='Finding state changed to remediation_approved'
                AND id>? AND (? IS NULL OR id<?) ORDER BY id LIMIT 1""",
                (assessment_id, finding_id, body["event_id"], next_event["id"] if next_event else None,
                 next_event["id"] if next_event else None)).fetchone()
            result = {"assessment_id": assessment_id, "finding_id": finding_id, "updated": finding["updated"],
                      "event_id": body["event_id"], "created": event["created"],
                      "approval_event_id": approval["id"] if approval else None,
                      "provenance": "saved_owner_plan_not_independently_verified",
                      **{key: clean[key] for key in ("owner", "due_date", "plan", "verification_note", "due_change_reason")}}
            db.commit()
            return result
        except Exception:
            db.rollback()
            raise
