"""Opt-in read of a validated, saved Guardian retest observation."""
import json
import math

from .guardian_retest import validate_retest


def inspect_retest(store, assessment_id, finding_id, body):
    if (not isinstance(body, dict) or set(body) != {"expected_updated", "event_id"}
            or type(body["event_id"]) is not int or not 0 < body["event_id"] < 2**53
            or type(body["expected_updated"]) not in (int, float)
            or not math.isfinite(body["expected_updated"]) or body["expected_updated"] <= 0):
        raise ValueError("Invalid retest inspection request.")
    with store._lock:
        db = store.db
        db.execute("BEGIN")
        try:
            finding = db.execute(
                "SELECT updated FROM security_assessment_findings WHERE assessment_id=? AND id=?",
                (assessment_id, finding_id)).fetchone()
            if not finding or finding["updated"] != body["expected_updated"]:
                raise ValueError("The finding changed. Refresh before inspecting its history.")
            event = db.execute(
                "SELECT detail,created FROM security_assessment_events WHERE assessment_id=? AND finding_id=? "
                "AND id=? AND kind='finding_retest_recorded'",
                (assessment_id, finding_id, body["event_id"])).fetchone()
            if not event or type(event["created"]) not in (int, float) or not math.isfinite(event["created"]) or event["created"] <= 0:
                raise ValueError("The saved retest is unavailable.")
            try:
                detail = json.loads(event["detail"])
                if (not isinstance(detail, dict) or set(detail) != {"outcome", "method", "reference", "observation", "plan_updated", "provenance"}
                        or detail["provenance"] != "owner_attested_unverified"):
                    raise ValueError
                clean = validate_retest({"expected_updated": finding["updated"], "expected_plan_updated": detail["plan_updated"],
                                         "outcome": detail["outcome"], "method": detail["method"],
                                         "reference": detail["reference"], "observation": detail["observation"],
                                         "owner_acknowledged": True})
            except (TypeError, ValueError):
                raise ValueError("The saved retest cannot be safely displayed.") from None
            result = {"assessment_id": assessment_id, "finding_id": finding_id, "updated": finding["updated"],
                      "event_id": body["event_id"], "created": event["created"], "provenance": detail["provenance"],
                      **{key: clean[key] for key in ("outcome", "method", "reference", "observation", "expected_plan_updated")}}
            db.commit()
            return result
        except Exception:
            db.rollback()
            raise
