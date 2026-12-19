"""Read-only exact-digest preflight for local Guardian report imports."""
from __future__ import annotations

import json
import math
import re
import time


def report_import_status(assessment: dict, parsed: dict) -> str:
    """Match the store's assessment-wide duplicate rule without exposing prior reports."""
    if (not isinstance(assessment, dict) or not isinstance(parsed, dict)
            or assessment.get("state") not in {"authorised", "active"}
            or type(assessment.get("authorization_expires")) not in (int, float)
            or not math.isfinite(assessment["authorization_expires"])
            or assessment["authorization_expires"] <= time.time()
            or not isinstance(assessment.get("methods"), list) or not isinstance(assessment.get("targets"), list)
            or "report_import" not in assessment["methods"]
            or parsed.get("target") not in assessment.get("targets", [])
            or not isinstance(parsed.get("sha256"), str)
            or not re.fullmatch(r"[a-f0-9]{64}", parsed["sha256"])):
        raise ValueError("current exact-target report-import authorisation is required")
    events = assessment.get("report_events")
    truncated = assessment.get("report_events_truncated", [])
    if (not isinstance(events, list) or len(events) > 1000 or not isinstance(truncated, list)
            or any(kind in {"sarif_imported", "bandit_imported"} for kind in truncated if isinstance(kind, str))
            or any(not isinstance(kind, str) for kind in truncated)):
        raise ValueError("saved report import history is incomplete")
    found = False
    for event in events:
        if not isinstance(event, dict):
            raise ValueError("saved report import metadata is invalid")
        if event.get("kind") not in {"sarif_imported", "bandit_imported"}:
            continue
        try:
            detail = json.loads(event["detail"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("saved report import metadata is invalid") from None
        if (not isinstance(detail, dict)
                or set(detail) != {"sha256", "target", "results_seen", "findings_imported", "provenance"}
                or not isinstance(detail["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", detail["sha256"])
                or not isinstance(detail["target"], str) or detail["target"] not in assessment.get("targets", [])
                or type(detail["results_seen"]) is not int or not 0 <= detail["results_seen"] <= 500
                or type(detail["findings_imported"]) is not int
                or not 0 <= detail["findings_imported"] <= min(200, detail["results_seen"])
                or detail["provenance"] != "unverified"):
            raise ValueError("saved report import metadata is invalid")
        found |= detail["sha256"] == parsed["sha256"]
    return "already_imported" if found else "available"
