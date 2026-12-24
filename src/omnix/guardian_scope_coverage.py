"""Read-only coverage inventory of saved Guardian activity, not proof of security."""
from __future__ import annotations

import json
import re

from .security_assessments import METHODS, normalize_target, report_markdown


def assessment_scope_coverage(assessment: dict) -> dict:
    """Compare permitted scope with recorded activity without exposing evidence text."""
    if not isinstance(assessment, dict) or not isinstance(assessment.get("report_events"), list):
        raise ValueError("complete saved assessment provenance is required")
    # Reuse the report's provenance checks, including its bounded-history guard.
    report_markdown(assessment)
    targets, methods = assessment.get("targets"), assessment.get("methods")
    if (not isinstance(targets, list) or not 1 <= len(targets) <= 20
            or any(not isinstance(target, str) or normalize_target(target) != target for target in targets)
            or len(set(targets)) != len(targets)
            or not isinstance(methods, list) or not methods
            or any(not isinstance(method, str) or method not in METHODS for method in methods)
            or len(set(methods)) != len(methods)
            or not isinstance(assessment.get("id"), str)
            or not re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", assessment["id"])):
        raise ValueError("saved assessment scope is invalid")
    rows = {(target, method): {"target": target, "method": method, "recorded": 0,
                              "partial": 0, "unverified_imports": 0}
            for target in targets for method in methods}
    reasons = {}
    event_methods = {"source_review_completed": "source_review",
                     "secret_review_completed": "secret_review",
                     "dependency_review_completed": "dependency_review",
                     "passive_http_review_completed": "website_passive",
                     "sarif_imported": "report_import", "bandit_imported": "report_import"}
    for event in assessment["report_events"]:
        if not isinstance(event, dict):
            raise ValueError("saved assessment activity is invalid")
        kind = event.get("kind")
        if kind not in event_methods:
            continue
        try:
            detail = json.loads(event["detail"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("saved assessment activity is invalid") from None
        if not isinstance(detail, dict):
            raise ValueError("saved assessment activity is invalid")
        method = event_methods[kind]
        target = detail.get("target") if kind in {
            "passive_http_review_completed", "sarif_imported", "bandit_imported"} else "workspace://current"
        if not isinstance(target, str) or (target, method) not in rows:
            raise ValueError("saved assessment activity is outside its recorded scope")
        if kind in {"source_review_completed", "secret_review_completed", "dependency_review_completed"}:
            allowed = {
                "source_review_completed": {"omnix-python-patterns-v1", "omnix-python-patterns-v2", "omnix-python-patterns-v3", "omnix-python-patterns-v4"},
                "secret_review_completed": {"omnix-python-secret-candidates-v1"},
                "dependency_review_completed": {"omnix-requirements-heuristics-v1", "omnix-pyproject-heuristics-v1",
                                                "omnix-package-json-heuristics-v1", "omnix-package-lock-corroboration-v1"},
            }
            if (detail.get("rule_set") not in allowed[kind] or not isinstance(detail.get("sha256"), str)
                    or not re.fullmatch(r"[a-f0-9]{64}", detail["sha256"])
                    or not isinstance(detail.get("path"), str) or not 1 <= len(detail["path"]) <= 400
                    or (kind != "dependency_review_completed" and
                        (type(detail.get("finding_count")) is not int or not 0 <= detail["finding_count"] <= 50))
                    or any(key in detail and type(detail[key]) is not bool for key in ("truncated", "traversal_truncated"))
                    or "skipped_files" in detail and (type(detail["skipped_files"]) is not int
                                                      or not 0 <= detail["skipped_files"] <= 100000)):
                raise ValueError("saved assessment activity is invalid")
        if kind == "passive_http_review_completed":
            headers = {"strict-transport-security", "content-security-policy-frame-ancestors",
                       "x-content-type-options", "referrer-policy", "permissions-policy", "x-frame-options"}
            if (detail.get("method") != "HEAD" or type(detail.get("status")) is not int
                    or not 200 <= detail["status"] < 300 or detail.get("body_retained") is not False
                    or not isinstance(detail.get("header_presence"), dict)
                    or set(detail["header_presence"]) != headers
                    or any(type(value) is not bool for value in detail["header_presence"].values())):
                raise ValueError("saved assessment activity is invalid")
        row = rows[target, method]
        row["recorded"] += 1
        causes = []
        if detail.get("truncated"):
            causes.append("result_limit")
        if detail.get("traversal_truncated"):
            causes.append("traversal_limit")
        if detail.get("skipped_files", 0):
            causes.append("skipped_files")
        if kind in {"source_review_completed", "secret_review_completed"} and detail.get("finding_count") == 50:
            causes.append("finding_limit")
        if kind in {"sarif_imported", "bandit_imported"} and detail.get("results_seen", 0) > detail.get("findings_imported", 0):
            causes.append("import_omissions")
        for cause in causes:
            key = (target, method, cause)
            reasons[key] = reasons.get(key, 0) + 1
        if (detail.get("truncated") or detail.get("traversal_truncated") or detail.get("skipped_files", 0)
                or kind in {"source_review_completed", "secret_review_completed"} and detail.get("finding_count") == 50):
            row["partial"] += 1
        if kind in {"sarif_imported", "bandit_imported"}:
            row["unverified_imports"] += 1
            if detail.get("results_seen", 0) > detail.get("findings_imported", 0):
                row["partial"] += 1
    return {"assessment_id": assessment["id"], "updated": assessment["updated"],
            "provenance": "saved_activity_not_complete_or_independently_verified",
            "rows": list(rows.values()), "partial_reasons": [
                {"target": target, "method": method, "reason": reason, "records": count}
                for (target, method, reason), count in sorted(reasons.items())]}
