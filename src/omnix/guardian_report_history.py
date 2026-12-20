"""Read-only comparison of saved external report import receipts."""
from __future__ import annotations

import json
import math
import re

from .security_assessments import normalize_target

_DIGEST = re.compile(r"[a-f0-9]{64}")


def _receipt(row):
    try:
        detail = json.loads(row["detail"])
    except (TypeError, ValueError):
        raise ValueError("Saved report receipt is invalid.") from None
    ident, created = row["id"], row["created"]
    if (type(ident) is not int or not 0 < ident < 2**53
            or type(created) not in (int, float) or not 0 < created <= 253402300799
            or not math.isfinite(created) or not isinstance(detail, dict)
            or set(detail) != {"sha256", "target", "results_seen", "findings_imported", "provenance"}
            or not isinstance(detail["sha256"], str) or not _DIGEST.fullmatch(detail["sha256"])
            or type(detail["results_seen"]) is not int or not 0 <= detail["results_seen"] <= 500
            or type(detail["findings_imported"]) is not int
            or not 0 <= detail["findings_imported"] <= min(200, detail["results_seen"])
            or detail["provenance"] != "unverified" or not isinstance(detail["target"], str)
            or normalize_target(detail["target"]) != detail["target"]):
        raise ValueError("Saved report receipt is invalid.")
    return {"event_id": ident, "created": created, "format": "sarif" if row["kind"] == "sarif_imported" else "bandit",
            **{key: detail[key] for key in ("sha256", "target", "results_seen", "findings_imported", "provenance")}}


def read_report_history(store, assessment_id: str, body: object) -> dict:
    """Read a bounded receipt page and optional comparison in one snapshot."""
    required = {"expected_updated", "target", "baseline_id", "current_id"}
    if not isinstance(body, dict) or set(body) not in (required, required | {"before_id"}):
        raise ValueError("Invalid saved report comparison request.")
    updated, target = body["expected_updated"], body["target"]
    baseline, current = body["baseline_id"], body["current_id"]
    before = body.get("before_id")
    if (type(updated) not in (int, float) or not 0 < updated <= 253402300799 or not math.isfinite(updated)
            or not isinstance(target, str) or len(target) > 400 or normalize_target(target) != target
            or not (before is None or type(before) is int and 0 < before < 2**53)
            or not (baseline is None and current is None or
                    type(baseline) is int and type(current) is int and
                    0 < baseline < 2**53 and 0 < current < 2**53 and baseline != current)):
        raise ValueError("Invalid saved report comparison request.")
    with store._lock:
        db = store.db
        db.execute("BEGIN")
        try:
            assessment = db.execute("SELECT updated,targets_json FROM security_assessments WHERE id=?",
                                    (assessment_id,)).fetchone()
            if not assessment or assessment["updated"] != updated:
                raise ValueError("Assessment changed. Refresh before reviewing saved reports.")
            targets = json.loads(assessment["targets_json"])
            if not isinstance(targets, list) or target not in targets:
                raise ValueError("The target is outside the saved assessment scope.")
            rows = db.execute(
                "SELECT id,kind,detail,created FROM security_assessment_events WHERE assessment_id=? "
                "AND kind IN ('sarif_imported','bandit_imported') AND (? IS NULL OR id < ?) "
                "ORDER BY id DESC LIMIT 21",
                (assessment_id, before, before)).fetchall()
            page = [_receipt(row) for row in rows]
            if any(item["target"] not in targets for item in page):
                raise ValueError("Saved report receipt is outside the assessment scope.")
            next_before = page[19]["event_id"] if len(page) > 20 else None
            receipts = [item for item in page[:20] if item["target"] == target]
            comparison = None
            if baseline is not None:
                selected = db.execute(
                    "SELECT id,kind,detail,created FROM security_assessment_events WHERE assessment_id=? "
                    "AND kind IN ('sarif_imported','bandit_imported') AND id IN (?,?)",
                    (assessment_id, baseline, current)).fetchall()
                by_id = {item["event_id"]: item for item in map(_receipt, selected) if item["target"] == target}
                first, second = by_id.get(baseline), by_id.get(current)
                if not first or not second or first["format"] != second["format"]:
                    raise ValueError("Choose two saved imports of the same format and exact target.")
                comparison = {"baseline_id": baseline, "current_id": current,
                              "results_count_difference": second["results_seen"] - first["results_seen"],
                              "imported_count_difference": second["findings_imported"] - first["findings_imported"],
                              "same_digest": first["sha256"] == second["sha256"],
                              "receipts": [first, second]}
            result = {"assessment_id": assessment_id, "updated": updated, "target": target,
                      "receipts": receipts, "next_before_id": next_before, "comparison": comparison,
                      "provenance": "saved_unverified_receipts_no_finding_comparison"}
            db.commit()
            return result
        except Exception:
            db.rollback()
            raise
