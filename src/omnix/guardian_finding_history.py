"""Bounded, metadata-only review of saved Guardian finding decisions."""
from __future__ import annotations

from datetime import date
import json
import math
import re

from .security_assessments import FINDING_STATES, REOPEN_CAUSES

EVENT_KINDS = ("finding_recorded", "finding_state_changed", "finding_reopened",
               "finding_remediation_updated", "finding_risk_accepted", "finding_risk_reviewed", "finding_retest_recorded", "finding_metadata_corrected")
PAGE_SIZE = 25


def _date(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("finding history date is invalid")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ValueError("finding history date is invalid") from None
    return value


def finding_history_event(row: dict) -> dict:
    """Project a saved event onto fixed fields. Never return free-text evidence."""
    kind, created, ident = row["kind"], row["created"], row["id"]
    if (kind not in EVENT_KINDS or type(ident) is not int or not 0 < ident < 2**53
            or type(created) not in (int, float) or not math.isfinite(created) or created <= 0):
        raise ValueError("finding history event is invalid")
    result = {"id": ident, "kind": kind, "created": created}
    if kind == "finding_state_changed":
        prefix = "Finding state changed to "
        detail = row["detail"]
        if not isinstance(detail, str) or not detail.startswith(prefix) or detail[len(prefix):] not in FINDING_STATES:
            raise ValueError("finding history state is invalid")
        result["state"] = detail[len(prefix):]
    elif kind == "finding_metadata_corrected":
        try:
            detail = json.loads(row["detail"])
        except (TypeError, ValueError):
            raise ValueError("finding correction history is invalid") from None
        from .guardian_finding_correction import FIELDS
        if (not isinstance(detail, dict) or detail.get("provenance") != "owner_reviewed_manual_correction"
                or not isinstance(detail.get("previous_state"), str) or detail["previous_state"] not in {"open", "triaged"}
                or not isinstance(detail.get("changed_fields"), list) or not detail["changed_fields"]
                or any(not isinstance(key, str) or key not in FIELDS for key in detail["changed_fields"])
                or len(set(detail["changed_fields"])) != len(detail["changed_fields"])):
            raise ValueError("finding correction history is invalid")
        result.update(changed_fields=detail["changed_fields"])
    elif kind == "finding_retest_recorded":
        from .guardian_retest import retest_metadata
        result.update(retest_metadata(row["detail"]))
    elif kind in {"finding_reopened", "finding_remediation_updated", "finding_risk_accepted", "finding_risk_reviewed"}:
        try:
            detail = json.loads(row["detail"])
        except (TypeError, ValueError):
            raise ValueError("finding history metadata is invalid") from None
        if not isinstance(detail, dict):
            raise ValueError("finding history metadata is invalid")
        if kind == "finding_reopened":
            if (not isinstance(detail.get("from_state"), str) or detail["from_state"] not in {"fixed", "accepted"}
                    or not isinstance(detail.get("cause"), str) or detail["cause"] not in REOPEN_CAUSES):
                raise ValueError("finding history reopen decision is invalid")
            result.update(from_state=detail["from_state"], cause=detail["cause"])
        elif kind == "finding_remediation_updated":
            if any(detail.get(key) is not None and not isinstance(detail[key], str)
                   for key in ("verification_note", "due_change_reason")):
                raise ValueError("finding history remediation metadata is invalid")
            result.update(due_date=_date(detail.get("due_date")),
                          verification_note_recorded=bool(detail.get("verification_note")),
                          due_change_reason_recorded=bool(detail.get("due_change_reason")))
        else:
            result["review_due_date"] = _date(detail.get("review_due_date"))
    return result


def read_finding_history(db, assessment_id: str, finding_id: str, body: object) -> dict:
    """Read a revision-bound page while the caller holds the Store lock."""
    if not isinstance(body, dict) or set(body) != {"before", "expected_updated"}:
        raise ValueError("finding history request is invalid")
    before, updated = body["before"], body["expected_updated"]
    if (before is not None and (type(before) is not int or not 0 < before < 2**53)
            or type(updated) not in (int, float) or not math.isfinite(updated) or updated <= 0):
        raise ValueError("finding history revision or cursor is invalid")
    finding = db.execute("SELECT updated,created FROM security_assessment_findings WHERE assessment_id=? AND id=?",
                         (assessment_id, finding_id)).fetchone()
    if not finding or finding["updated"] != updated:
        raise ValueError("finding changed or was removed; refresh before reviewing history")
    if type(finding["created"]) not in (int, float) or not math.isfinite(finding["created"]) or finding["created"] <= 0:
        raise ValueError("finding history creation date is invalid")
    if before is not None:
        cursor = db.execute("SELECT kind FROM security_assessment_events WHERE assessment_id=? AND finding_id=? AND id=?",
                            (assessment_id, finding_id, before)).fetchone()
        if not cursor or cursor["kind"] not in EVENT_KINDS:
            raise ValueError("finding history cursor is invalid")
    rows = db.execute(
        "SELECT id,kind,detail,created FROM security_assessment_events WHERE assessment_id=? AND finding_id=? "
        "AND kind IN (?,?,?,?,?,?,?,?) AND (? IS NULL OR id < ?) ORDER BY id DESC LIMIT ?",
        (assessment_id, finding_id, *EVENT_KINDS, before, before, PAGE_SIZE + 1)).fetchall()
    events = [finding_history_event(dict(row)) for row in rows[:PAGE_SIZE]]
    return {"assessment_id": assessment_id, "finding_id": finding_id, "updated": updated,
            "finding_created": finding["created"], "events": events,
            "next_before": events[-1]["id"] if len(rows) > PAGE_SIZE else None,
            "provenance": "saved_decisions_not_independent_verification"}
