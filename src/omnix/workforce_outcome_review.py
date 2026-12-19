"""Read-only, bounded inspection of the exact cohorts behind a proposal."""

import hashlib
import json
import math
import re
from .usage_evidence import unreported_usage_tasks


def _digest(ids: list[str]) -> str:
    return hashlib.sha256(json.dumps(ids, separators=(",", ":")).encode()).hexdigest()


def _cohort(db, rows, limit: int, truncated: bool) -> dict:
    ids = [row["id"] for row in rows]
    incomplete = unreported_usage_tasks(db, ids)
    ratings = {row["task_id"]: row["rating"] for row in db.execute(
        "SELECT task_id,rating FROM task_learning WHERE task_id IN (SELECT value FROM json_each(?))",
        (json.dumps(ids),))}
    usage = {row["task_id"]: row for row in db.execute(
        """SELECT task_id,SUM(input_tokens+output_tokens) AS tokens,
                  MAX(CASE WHEN input_tokens>0 OR output_tokens>0 THEN 1 ELSE 0 END) AS reported
           FROM usage WHERE task_id IN (SELECT value FROM json_each(?)) GROUP BY task_id""", (json.dumps(ids),))}
    entries = []
    for row in rows:
        duration = None
        if row["started"] is not None and row["finished"] is not None:
            elapsed = float(row["finished"]) - float(row["started"])
            if math.isfinite(elapsed):
                duration = round(max(0.0, elapsed), 2)
        measured = usage.get(row["id"])
        entries.append({"task_id": row["id"], "state": row["state"], "attempts": max(0, int(row["attempts"] or 0)),
                        "duration_seconds": duration, "owner_rating": ratings.get(row["id"]),
                        "provider_reported_tokens": max(0, int(measured["tokens"] or 0)) if measured and measured["reported"] and row["id"] not in incomplete else None})
    review_digest = hashlib.sha256(json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"sample_count": len(rows), "sample_sha256": _digest(ids), "sample_truncated": truncated,
            "review_sha256": review_digest, "entries": entries[:limit], "entries_truncated": len(rows) > limit}


def proposal_outcome_review(db, proposal: dict, baseline_current: bool, entry_limit: int = 20,
                            include_candidate: bool = True) -> dict:
    """Reconstruct only matching saved cohorts. Never read prompts or results."""
    evidence = proposal["evidence"]
    expected = evidence.get("sampled_task_ids_sha256")
    baseline = None
    if baseline_current and isinstance(expected, str) and re.fullmatch(r"[0-9a-f]{64}", expected):
        rows = db.execute("""SELECT j.id,j.state,j.attempts,j.started,j.finished
            FROM jobs j LEFT JOIN delegations d ON d.child_job_id=j.id
            WHERE j.parent_job_id IS NOT NULL AND j.state IN ('completed','failed')
              AND CASE WHEN json_valid(j.policy_json) THEN json_extract(j.policy_json,'$.workforce_id') END=?
              AND CASE WHEN json_valid(j.policy_json) THEN json_extract(j.policy_json,'$.agent_id') END=?
              AND CASE WHEN json_valid(j.policy_json) THEN json_extract(j.policy_json,'$.workforce_revision') END=?
              AND COALESCE(d.role,'specialist')=? ORDER BY j.updated DESC,j.rowid DESC LIMIT 500""",
            (proposal["workforce_id"], proposal["agent_id"], proposal["source_revision"], proposal["agent_role"])).fetchall()
        if _digest([row["id"] for row in rows]) == expected:
            baseline = _cohort(db, rows, entry_limit, len(rows) == 500)
    follow_up = None
    if proposal.get("applied_revision") and proposal["state"] in {"applied", "rolled_back"}:
        rows = db.execute("""SELECT j.id,j.state,j.attempts,j.started,j.finished
            FROM jobs j LEFT JOIN delegations d ON d.child_job_id=j.id
            WHERE j.parent_job_id IS NOT NULL AND j.state IN ('completed','failed','cancelled')
              AND CASE WHEN json_valid(j.policy_json) THEN json_extract(j.policy_json,'$.workforce_id') END=?
              AND CASE WHEN json_valid(j.policy_json) THEN json_extract(j.policy_json,'$.agent_id') END=?
              AND CASE WHEN json_valid(j.policy_json) THEN json_extract(j.policy_json,'$.workforce_revision') END=?
              AND COALESCE(d.role,'specialist')=? ORDER BY j.rowid DESC LIMIT 101""",
            (proposal["workforce_id"], proposal["agent_id"], proposal["applied_revision"], proposal["agent_role"])).fetchall()
        if rows:
            follow_up = _cohort(db, rows[:100], entry_limit, len(rows) > 100)
    result = {"proposal_id": proposal["id"], "baseline": baseline, "follow_up": follow_up, "baseline_expected_sha256": expected,
              "applied_revision": proposal.get("applied_revision"),
              "provenance": "bounded_local_outcome_metadata_no_task_content_or_execution"}
    if include_candidate:
        from .workforce_candidate_comparison import historical_candidate_comparison
        from .workforce_applied_monitor import applied_monitor_comparison
        from .workforce_restored_monitor import restored_monitor_comparison
        result["candidate_comparison"] = historical_candidate_comparison(db, proposal, baseline_current)
        result["applied_monitor"] = applied_monitor_comparison(db, proposal, baseline_current)
        result["restored_monitor"] = restored_monitor_comparison(db, proposal, result["applied_monitor"])
    return result


def proposal_outcome_page(db, proposal: dict, baseline_current: bool, cohort: str,
                          offset: int, expected_sha256: str) -> dict:
    """Page the same bounded metadata snapshot shown in the proposal review."""
    if (cohort not in {"baseline", "follow_up"} or isinstance(offset, bool) or not isinstance(offset, int)
            or not 0 <= offset < 500 or offset % 20 or not isinstance(expected_sha256, str)
            or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256)):
        raise ValueError("outcome review page parameters are invalid")
    sample = proposal_outcome_review(db, proposal, baseline_current, entry_limit=500, include_candidate=False)[cohort]
    if not sample or sample["review_sha256"] != expected_sha256 or offset >= sample["sample_count"]:
        raise ValueError("outcome review changed or is unavailable; reload the comparison")
    end = min(offset + 20, sample["sample_count"])
    return {"proposal_id": proposal["id"], "cohort": cohort, "offset": offset,
            "sample_count": sample["sample_count"], "sample_sha256": sample["sample_sha256"],
            "review_sha256": sample["review_sha256"], "entries": sample["entries"][offset:end],
            "next_offset": end if end < sample["sample_count"] else None}
