"""Explicit, read-only inspection of a saved owner risk decision."""
import json
import math
import re
import unicodedata
from datetime import date

from .security_assessments import EMAIL, SECRET


def inspect_risk_decision(store, assessment_id, finding_id, body):
    if (not isinstance(body, dict) or set(body) != {"expected_updated", "event_id"}
            or type(body["event_id"]) is not int or not 0 < body["event_id"] < 2**53
            or type(body["expected_updated"]) not in (int, float)
            or not 0 < body["expected_updated"] <= 253402300799
            or not math.isfinite(body["expected_updated"])):
        raise ValueError("Invalid risk decision inspection request.")
    with store._lock:
        db = store.db
        db.execute("BEGIN")
        try:
            finding = db.execute("SELECT updated FROM security_assessment_findings WHERE assessment_id=? AND id=?",
                                 (assessment_id, finding_id)).fetchone()
            if not finding or finding["updated"] != body["expected_updated"]:
                raise ValueError("The finding changed. Refresh before inspecting its history.")
            event = db.execute("""SELECT kind,detail,created FROM security_assessment_events
                WHERE assessment_id=? AND finding_id=? AND id=?
                AND kind IN ('finding_risk_accepted','finding_risk_reviewed')""",
                (assessment_id, finding_id, body["event_id"])).fetchone()
            if not event:
                raise ValueError("The saved risk decision is unavailable.")
            try:
                detail = json.loads(event["detail"])
                if not isinstance(detail, dict) or set(detail) != {"rationale", "review_due_date"}:
                    raise ValueError
                rationale, due = detail["rationale"], detail["review_due_date"]
                if (not isinstance(rationale, str) or len(rationale) > 500 or len(rationale.strip()) < 20
                        or SECRET.search(rationale) or EMAIL.search(rationale)
                        or any(unicodedata.category(char) in {"Cc", "Cf"} for char in rationale)
                        or not isinstance(due, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due)
                        or date.fromisoformat(due).isoformat() != due
                        or type(event["created"]) not in (int, float)
                        or not 0 < event["created"] <= 253402300799 or not math.isfinite(event["created"])):
                    raise ValueError
            except (TypeError, ValueError):
                raise ValueError("The saved risk decision cannot be safely displayed.") from None
            result = {"assessment_id": assessment_id, "finding_id": finding_id, "updated": finding["updated"],
                      "event_id": body["event_id"], "kind": event["kind"], "created": event["created"],
                      "rationale": rationale, "review_due_date": due, "provenance": "owner_attested_unverified"}
            db.commit()
            return result
        except Exception:
            db.rollback()
            raise
