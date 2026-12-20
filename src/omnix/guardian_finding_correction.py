"""Owner-reviewed corrections to manual Guardian findings. No execution or scope changes."""
from __future__ import annotations

import json
import math
import time

from .security_assessments import validate_finding

FIELDS = ("title", "severity", "summary", "recommendation")


def correct_manual_finding(db, assessment_id: str, finding_id: str, body: object) -> dict:
    """Atomically correct a manual finding, preserving the previous text locally."""
    if (not isinstance(body, dict) or set(body) != {*FIELDS, "expected_updated", "expected_assessment_updated", "owner_acknowledged"}
            or body["owner_acknowledged"] is not True
            or any(type(body[key]) not in (int, float) or not math.isfinite(body[key]) or body[key] <= 0
                   for key in ("expected_updated", "expected_assessment_updated"))):
        raise ValueError("reviewed finding correction fields are invalid")
    with db:
        db.execute("BEGIN IMMEDIATE")
        assessment = db.execute("SELECT state,updated,targets_json,authorization_expires FROM security_assessments WHERE id=?",
                                (assessment_id,)).fetchone()
        finding = db.execute("SELECT * FROM security_assessment_findings WHERE assessment_id=? AND id=?",
                             (assessment_id, finding_id)).fetchone()
        now = time.time()
        if (not assessment or not finding or assessment["updated"] != body["expected_assessment_updated"]
                or finding["updated"] != body["expected_updated"]):
            raise ValueError("assessment or finding changed; review the correction again")
        if (assessment["state"] not in {"authorised", "active", "paused"} or assessment["authorization_expires"] is None
                or assessment["authorization_expires"] <= now or finding["state"] not in {"open", "triaged"}):
            raise ValueError("correction requires a current authorised assessment and an open or triaged finding")
        # Only the manual entry path records this exact creation detail. Review,
        # imported and carried records retain their original provenance.
        creation = db.execute("SELECT detail FROM security_assessment_events WHERE assessment_id=? AND finding_id=? AND kind='finding_recorded' ORDER BY id LIMIT 1",
                              (assessment_id, finding_id)).fetchone()
        if (not creation or creation["detail"] != "A bounded finding summary was recorded"
                or finding["source"].casefold().startswith(("omni-x", "imported sarif", "imported bandit", "carry-forward "))):
            raise ValueError("only manually recorded findings can be corrected")
        decision = db.execute("SELECT 1 FROM security_assessment_events WHERE assessment_id=? AND finding_id=? "
                              "AND kind NOT IN ('finding_recorded','finding_state_changed','finding_metadata_corrected') LIMIT 1",
                              (assessment_id, finding_id)).fetchone()
        other_transition = db.execute("SELECT 1 FROM security_assessment_events WHERE assessment_id=? AND finding_id=? "
                                      "AND kind='finding_state_changed' AND detail != 'Finding state changed to triaged' LIMIT 1",
                                      (assessment_id, finding_id)).fetchone()
        if decision or other_transition:
            raise ValueError("findings with remediation, risk, retest or other decisions cannot be corrected")
        count = db.execute("SELECT COUNT(*) FROM security_assessment_events WHERE assessment_id=? AND finding_id=? AND kind='finding_metadata_corrected'",
                           (assessment_id, finding_id)).fetchone()[0]
        if count >= 10:
            raise ValueError("finding reached its 10 correction limit")
        clean = validate_finding({**{key: body[key] for key in FIELDS}, "target": finding["target"], "source": finding["source"]},
                                 {"targets": json.loads(assessment["targets_json"])})
        original = {key: finding[key] for key in FIELDS}
        changed = [key for key in FIELDS if clean[key] != original[key]]
        # Do not duplicate unsafe values when correcting a legacy record.
        previous = {}
        for key in FIELDS:
            try:
                validate_finding({**clean, key: original[key]}, {"targets": [finding["target"]]})
                previous[key] = original[key]
            except ValueError:
                previous[key] = "[redacted]"
        if not changed:
            raise ValueError("the correction does not change the finding")
        now = max(now, math.nextafter(finding["updated"], math.inf), math.nextafter(assessment["updated"], math.inf))
        cursor = db.execute("UPDATE security_assessment_findings SET title=?,severity=?,summary=?,recommendation=?,state='open',updated=? "
                            "WHERE assessment_id=? AND id=? AND updated=?",
                            (*[clean[key] for key in FIELDS], now, assessment_id, finding_id, finding["updated"]))
        if cursor.rowcount != 1:
            raise ValueError("finding changed; review the correction again")
        db.execute("UPDATE security_assessments SET updated=? WHERE id=?", (now, assessment_id))
        detail = json.dumps({"previous": previous, "changed_fields": changed, "previous_state": finding["state"],
                             "provenance": "owner_reviewed_manual_correction"}, separators=(",", ":"), sort_keys=True)
        db.execute("INSERT INTO security_assessment_events(assessment_id,finding_id,kind,detail,created) VALUES (?,?,'finding_metadata_corrected',?,?)",
                   (assessment_id, finding_id, detail, now))
    return {"id": finding_id, "assessment_id": assessment_id, "state": "open", "updated": now}
