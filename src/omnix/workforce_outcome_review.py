"""Read-only, bounded inspection of the exact cohorts behind a proposal."""

import hashlib
import json
import math
import re


def _digest(ids: list[str]) -> str:
    return hashlib.sha256(json.dumps(ids, separators=(",", ":")).encode()).hexdigest()


def _cohort(db, rows, limit: int, truncated: bool) -> dict:
    ids = [row["id"] for row in rows]
    ratings = {row["task_id"]: row["rating"] for row in db.execute(
        "SELECT task_id,rating FROM task_learning WHERE task_id IN (SELECT value FROM json_each(?))",
        (json.dumps(ids),))}
    usage = {row["task_id"]: row for row in db.execute(
        """SELECT task_id,SUM(input_tokens+output_tokens) AS tokens,
                  MAX(CASE WHEN input_tokens>0 OR output_tokens>0 THEN 1 ELSE 0 END) AS reported
           FROM usage WHERE task_id IN (SELECT value FROM json_each(?)) GROUP BY task_id""", (json.dumps(ids),))}
    entries = []
    for row in rows[:limit]:
        duration = None
        if row["started"] is not None and row["finished"] is not None:
            elapsed = float(row["finished"]) - float(row["started"])
            if math.isfinite(elapsed):
                duration = round(max(0.0, elapsed), 2)
        measured = usage.get(row["id"])
        entries.append({"task_id": row["id"], "state": row["state"], "attempts": max(0, int(row["attempts"] or 0)),
                        "duration_seconds": duration, "owner_rating": ratings.get(row["id"]),
                        "provider_reported_tokens": max(0, int(measured["tokens"] or 0)) if measured and measured["reported"] else None})
    return {"sample_count": len(rows), "sample_sha256": _digest(ids), "sample_truncated": truncated,
            "entries": entries, "entries_truncated": len(rows) > limit}


def proposal_outcome_review(db, proposal: dict, baseline_current: bool) -> dict:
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
            baseline = _cohort(db, rows, 20, len(rows) == 500)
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
            follow_up = _cohort(db, rows[:100], 20, len(rows) > 100)
    return {"baseline": baseline, "follow_up": follow_up, "baseline_expected_sha256": expected,
            "applied_revision": proposal.get("applied_revision"),
            "provenance": "bounded_local_outcome_metadata_no_task_content_or_execution"}
