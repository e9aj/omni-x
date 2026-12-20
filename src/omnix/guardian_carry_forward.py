"""Create a locally reviewed finding in a separately authorised assessment."""
from __future__ import annotations

import json
import math
import re
import time
import uuid

from .security_assessments import validate_finding

_ID = re.compile(r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}")


def carry_forward_finding(db, destination_id: str, body: object) -> dict:
    """Called with the Store lock held. The write transaction also fences other processes."""
    fields = {"source_assessment_id", "source_finding_id", "expected_source_updated", "expected_finding_updated",
              "expected_destination_updated", "title", "severity", "summary", "recommendation", "owner_acknowledged"}
    if not isinstance(body, dict) or set(body) != fields or body["owner_acknowledged"] is not True:
        raise ValueError("reviewed carry-forward fields are invalid")
    source_id, finding_id = body["source_assessment_id"], body["source_finding_id"]
    if (not isinstance(source_id, str) or not _ID.fullmatch(source_id) or source_id == destination_id
            or not isinstance(finding_id, str) or not _ID.fullmatch(finding_id)
            or any(type(body[key]) not in (int, float) or not math.isfinite(body[key]) or body[key] <= 0
                   for key in ("expected_source_updated", "expected_finding_updated", "expected_destination_updated"))):
        raise ValueError("carry-forward identities or revisions are invalid")
    with db:
        db.execute("BEGIN IMMEDIATE")
        destination = db.execute("SELECT * FROM security_assessments WHERE id=?", (destination_id,)).fetchone()
        source = db.execute("SELECT updated FROM security_assessments WHERE id=?", (source_id,)).fetchone()
        finding = db.execute("SELECT * FROM security_assessment_findings WHERE id=? AND assessment_id=?",
                             (finding_id, source_id)).fetchone()
        now = time.time()
        if (not destination or not source or not finding or destination["updated"] != body["expected_destination_updated"]
                or source["updated"] != body["expected_source_updated"] or finding["updated"] != body["expected_finding_updated"]):
            raise ValueError("assessment or finding changed; review the carry-forward again")
        if (destination["state"] not in {"authorised", "active", "paused"} or destination["authorization_expires"] is None
                or destination["authorization_expires"] <= now):
            raise ValueError("carry-forward requires a current authorised destination assessment")
        targets = json.loads(destination["targets_json"])
        if finding["target"] not in targets:
            raise ValueError("the original target is outside the destination's exact authorised scope")
        source_label = f"Carry-forward {finding_id}"
        clean = validate_finding({"title": body["title"], "severity": body["severity"], "target": finding["target"],
                                  "source": source_label, "summary": body["summary"], "recommendation": body["recommendation"]},
                                 {"targets": targets})
        if db.execute("SELECT 1 FROM security_assessment_findings WHERE assessment_id=? AND source=?",
                      (destination_id, source_label)).fetchone():
            raise ValueError("this source finding was already carried forward to the destination")
        if db.execute("SELECT COUNT(*) FROM security_assessment_findings WHERE assessment_id=?", (destination_id,)).fetchone()[0] >= 1000:
            raise ValueError("this assessment reached its 1,000 finding limit")
        ident = str(uuid.uuid4())
        db.execute("INSERT INTO security_assessment_findings(id,assessment_id,title,severity,target,source,summary,recommendation,state,created,updated) "
                   "VALUES (?,?,?,?,?,?,?,?,'open',?,?)", (ident, destination_id, clean["title"], clean["severity"], clean["target"],
                                                         source_label, clean["summary"], clean["recommendation"], now, now))
        db.execute("UPDATE security_assessments SET updated=? WHERE id=?", (now, destination_id))
        db.execute("INSERT INTO security_assessment_events(assessment_id,finding_id,kind,detail,created) VALUES (?,?,'finding_recorded',?,?)",
                   (destination_id, ident, f"Owner reviewed carry-forward from assessment {source_id}, finding {finding_id}", now))
    return {"id": ident, "assessment_id": destination_id, "state": "open", "target": clean["target"], "source": source_label}
