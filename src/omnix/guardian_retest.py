"""Record a bounded, owner-attested local retest without executing a test."""
from __future__ import annotations

import json
import math
import time
import unicodedata

from .security_assessments import EMAIL, SECRET


def validate_retest(body: object) -> dict:
    keys = {"expected_updated", "expected_plan_updated", "outcome", "method",
            "reference", "observation", "owner_acknowledged"}
    if not isinstance(body, dict) or set(body) != keys or body["owner_acknowledged"] is not True:
        raise ValueError("retest requires an explicitly reviewed owner observation")
    for key in ("expected_updated", "expected_plan_updated"):
        value = body[key]
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= 253402300799:
            raise ValueError("retest revision is invalid")
    if body["outcome"] not in ("pass", "fail", "inconclusive"):
        raise ValueError("retest outcome must be pass, fail or inconclusive")
    clean = dict(body)
    for key, limit in (("method", 180), ("reference", 100), ("observation", 400)):
        value = body[key]
        if (not isinstance(value, str) or not value.strip() or len(value) > limit
                or any(unicodedata.category(char) in {"Cc", "Cf"} for char in value)
                or SECRET.search(value) or EMAIL.search(value)):
            raise ValueError("retest text is empty, oversized or potentially sensitive")
        clean[key] = value.strip()
    return clean


def retest_metadata(raw: str) -> dict:
    """Validate saved provenance and expose only the outcome to history and reports."""
    try:
        detail = json.loads(raw)
        if (not isinstance(detail, dict)
                or set(detail) != {"outcome", "method", "reference", "observation", "plan_updated", "provenance"}
                or detail["provenance"] != "owner_attested_unverified"):
            raise ValueError
        validate_retest({"expected_updated": detail["plan_updated"], "expected_plan_updated": detail["plan_updated"],
                         "outcome": detail["outcome"], "method": detail["method"], "reference": detail["reference"],
                         "observation": detail["observation"], "owner_acknowledged": True})
    except (TypeError, ValueError):
        raise ValueError("saved retest provenance is invalid") from None
    return {"outcome": detail["outcome"]}


def record_retest(store, assessment_id: str, finding_id: str, body: object) -> dict:
    """Bind the saved observation to the current approved plan. Never change finding state."""
    clean = validate_retest(body)
    with store._lock, store.db:
        store.db.execute("BEGIN IMMEDIATE")
        assessment = store.db.execute(
            "SELECT state,targets_json,authorization_expires,updated FROM security_assessments WHERE id=?", (assessment_id,)).fetchone()
        finding = store.db.execute(
            "SELECT state,target,updated FROM security_assessment_findings WHERE assessment_id=? AND id=?",
            (assessment_id, finding_id)).fetchone()
        if (not assessment or assessment["state"] not in {"authorised", "active", "paused"}
                or not isinstance(assessment["authorization_expires"], (int, float))
                or not math.isfinite(assessment["authorization_expires"]) or assessment["authorization_expires"] <= time.time()
                or not finding or finding["state"] != "remediation_approved"
                or finding["target"] not in json.loads(assessment["targets_json"])):
            raise ValueError("retest requires an open assessment and an approved in-scope finding")
        if finding["updated"] != clean["expected_updated"]:
            raise ValueError("finding changed; refresh before recording the retest")
        params = (assessment_id, finding_id)
        approval = store.db.execute(
            "SELECT id FROM security_assessment_events WHERE assessment_id=? AND finding_id=? "
            "AND kind='finding_state_changed' AND detail='Finding state changed to remediation_approved' "
            "ORDER BY id DESC LIMIT 1", params).fetchone()
        baseline = store.db.execute(
            "SELECT detail FROM security_assessment_events WHERE assessment_id=? AND finding_id=? "
            "AND kind='finding_remediation_updated' AND id<? ORDER BY id DESC LIMIT 1",
            (*params, approval["id"] if approval else 0)).fetchone()
        latest = store.db.execute(
            "SELECT detail,created FROM security_assessment_events WHERE assessment_id=? AND finding_id=? "
            "AND kind='finding_remediation_updated' ORDER BY id DESC LIMIT 1", params).fetchone()
        if not baseline or not latest or latest["created"] != clean["expected_plan_updated"]:
            raise ValueError("approved remediation revision changed; refresh before recording the retest")
        approved = json.loads(baseline["detail"])
        current = json.loads(latest["detail"])
        revisions = store.db.execute(
            "SELECT detail FROM security_assessment_events WHERE assessment_id=? AND finding_id=? "
            "AND kind='finding_remediation_updated' AND id>? ORDER BY id LIMIT 201",
            (*params, approval["id"])).fetchall()
        if len(revisions) > 200:
            raise ValueError("remediation history exceeds the review limit")
        if (not approved.get("owner") or not approved.get("plan")
                or any(any(json.loads(revision["detail"]).get(key) != approved.get(key)
                           for key in ("owner", "due_date", "plan")) for revision in revisions)
                or any(current.get(key) != approved.get(key) for key in ("owner", "due_date", "plan"))):
            raise ValueError("remediation approval must be renewed before recording the retest")
        count = store.db.execute(
            "SELECT COUNT(*) FROM security_assessment_events WHERE assessment_id=? AND finding_id=? "
            "AND kind='finding_retest_recorded'", params).fetchone()[0]
        if count >= 20:
            raise ValueError("finding reached its 20 retest record limit")
        assessment_count = store.db.execute(
            "SELECT COUNT(*) FROM security_assessment_events WHERE assessment_id=? AND kind='finding_retest_recorded'",
            (assessment_id,)).fetchone()[0]
        if assessment_count >= 200:
            raise ValueError("assessment reached its 200 retest record limit")
        now = max(time.time(), math.nextafter(finding["updated"], math.inf), math.nextafter(assessment["updated"], math.inf))
        detail = json.dumps({key: clean[key] for key in ("outcome", "method", "reference", "observation")}
                            | {"plan_updated": latest["created"], "provenance": "owner_attested_unverified"},
                            separators=(",", ":"))
        store.db.execute("INSERT INTO security_assessment_events(assessment_id,finding_id,kind,detail,created) "
                         "VALUES (?,?,'finding_retest_recorded',?,?)", (*params, detail, now))
        store.db.execute("UPDATE security_assessment_findings SET updated=? WHERE assessment_id=? AND id=?",
                         (now, *params))
        store.db.execute("UPDATE security_assessments SET updated=? WHERE id=?", (now, assessment_id))
    return next(item for item in store.security_assessment(assessment_id)["findings"] if item["id"] == finding_id)
