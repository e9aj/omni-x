"""Bounded import of untrusted PyCQA Bandit JSON reports. Never runs a scanner."""

import base64
import binascii
import hashlib
import json
import math
import re
import time

from .security_assessments import normalize_target

SEVERITIES = {"HIGH": "high", "MEDIUM": "medium", "LOW": "low", "UNDEFINED": "informational"}


def _finding(target: str, rule: str, severity: str, confidence: str, line: int) -> dict:
    return {"title": f"Imported Bandit rule {rule}", "severity": SEVERITIES[severity], "target": target,
            "source": "Imported Bandit JSON; provenance unverified",
            "summary": f"Bandit reported {rule} at line {line}, severity {severity}, confidence {confidence}. These claims and the location are unverified; no source text or report messages were retained.",
            "recommendation": "Review the original report and affected code manually before confirming or closing this finding."}


def valid_bandit_finding(item: dict, target: str) -> bool:
    if not isinstance(item, dict) or not isinstance(item.get("summary"), str):
        return False
    match = re.match(r"^Bandit reported (B[0-9]{3}) at line ([1-9][0-9]{0,9}), severity (HIGH|MEDIUM|LOW|UNDEFINED), confidence (HIGH|MEDIUM|LOW|UNDEFINED)\.", item["summary"])
    if not match or int(match[2]) > 2_147_483_647:
        return False
    return item == _finding(target, match[1], match[3], match[4], int(match[2]))


def import_bandit_base64(encoded: object, target: object) -> dict:
    if not isinstance(encoded, str) or not 1 <= len(encoded) <= 800_000:
        raise ValueError("Bandit report must be bounded base64 JSON")
    try:
        raw = base64.b64decode(encoded, validate=True)
        if not 1 <= len(raw) <= 600_000:
            raise ValueError("Bandit report exceeds the 600 KB limit")

        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate field")
                result[key] = value
            return result

        def reject_constant(_value):
            raise ValueError("non-finite number")

        report = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=reject_constant)
    except (binascii.Error, UnicodeError, ValueError, RecursionError):
        raise ValueError("Bandit report is invalid bounded UTF-8 JSON") from None
    if not isinstance(report, dict) or not isinstance(report.get("errors"), list) or report["errors"]:
        raise ValueError("Bandit report contains errors or lacks complete error metadata")
    results = report.get("results")
    if not isinstance(results, list) or len(results) > 200:
        raise ValueError("Bandit report must contain at most 200 results; split incomplete reports before import")
    clean_target = normalize_target(target)
    findings = []
    for item in results:
        if not isinstance(item, dict):
            raise ValueError("Bandit result is invalid")
        rule, severity, confidence, line = (item.get(key) for key in ("test_id", "issue_severity", "issue_confidence", "line_number"))
        if (not isinstance(rule, str) or not re.fullmatch(r"B[0-9]{3}", rule)
                or not isinstance(severity, str) or severity not in SEVERITIES
                or not isinstance(confidence, str) or confidence not in SEVERITIES
                or isinstance(line, bool) or not isinstance(line, int) or not 1 <= line <= 2_147_483_647):
            raise ValueError("Bandit result metadata is invalid")
        # Report text, code, paths, URLs and other fields are deliberately discarded.
        findings.append(_finding(clean_target, rule, severity, confidence, line))
    return {"sha256": hashlib.sha256(raw).hexdigest(), "target": clean_target, "results_seen": len(results), "findings": findings}


def compare_saved_bandit_report(assessment: dict, parsed: dict) -> dict:
    """Compare local report metadata with the last saved import for this exact target."""
    if (not isinstance(assessment, dict) or not isinstance(parsed, dict)
            or assessment.get("state") not in {"authorised", "active"}
            or type(assessment.get("authorization_expires")) not in {int, float}
            or not math.isfinite(assessment["authorization_expires"])
            or assessment["authorization_expires"] <= time.time()
            or "report_import" not in assessment.get("methods", [])
            or parsed.get("target") not in assessment.get("targets", [])):
        raise ValueError("current exact-target report-import authorisation is required")
    if (not isinstance(parsed.get("sha256"), str) or not re.fullmatch(r"[a-f0-9]{64}", parsed["sha256"])
            or type(parsed.get("results_seen")) is not int or not 0 <= parsed["results_seen"] <= 200
            or not isinstance(parsed.get("findings"), list) or len(parsed["findings"]) != parsed["results_seen"]):
        raise ValueError("selected Bandit report metadata is invalid")
    events = assessment.get("report_events")
    if not isinstance(events, list) or len(events) > 1000 or assessment.get("report_events_truncated"):
        raise ValueError("saved report import history is incomplete")
    baseline = None
    for event in reversed(events):
        if not isinstance(event, dict):
            raise ValueError("saved report import metadata is invalid")
        if event.get("kind") != "bandit_imported":
            continue
        try:
            candidate = json.loads(event["detail"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("saved report import metadata is invalid") from None
        if not isinstance(candidate, dict):
            raise ValueError("saved report import metadata is invalid")
        if candidate.get("target") != parsed["target"]:
            continue
        if (set(candidate) != {"sha256", "target", "results_seen", "findings_imported", "provenance"}
                or not isinstance(candidate["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", candidate["sha256"])
                or type(candidate["results_seen"]) is not int or not 0 <= candidate["results_seen"] <= 200
                or type(candidate["findings_imported"]) is not int
                or candidate["findings_imported"] != candidate["results_seen"] or candidate["provenance"] != "unverified"):
            raise ValueError("saved report import metadata is invalid")
        baseline = candidate
        break
    if baseline is None:
        raise ValueError("no saved Bandit import exists for this exact target")
    unchanged = baseline["sha256"] == parsed["sha256"] and baseline["results_seen"] == parsed["results_seen"]
    return {"target": parsed["target"], "baseline_sha256": baseline["sha256"], "current_sha256": parsed["sha256"],
            "baseline_results_seen": baseline["results_seen"], "current_results_seen": parsed["results_seen"],
            "status": "unchanged" if unchanged else "changed_requires_owner_review", "findings_changed": False,
            "provenance": "unverified_external_report_read_only_comparison"}
