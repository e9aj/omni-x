"""Conservative, read-only matching of historical specialist outcomes."""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import defaultdict
from .usage_evidence import unreported_usage_tasks
from .workforce_assignment_evidence import assignment_fingerprint

_TOOLS = {"read_file", "list_directory", "search_text", "write_file"}


def _digest(ids: list[str]) -> str:
    return hashlib.sha256(json.dumps(ids, separators=(",", ":")).encode()).hexdigest()


def _rows(db, proposal: dict, revision: str, limit: int):
    return db.execute("""SELECT j.id,j.state,j.started,j.finished,j.policy_json,j.prompt,COALESCE(d.role,'specialist') AS delegation_role
        FROM jobs j LEFT JOIN delegations d ON d.child_job_id=j.id
        WHERE j.parent_job_id IS NOT NULL AND j.state IN ('completed','failed')
          AND CASE WHEN json_valid(j.policy_json) THEN json_extract(j.policy_json,'$.workforce_id') END=?
          AND CASE WHEN json_valid(j.policy_json) THEN json_extract(j.policy_json,'$.agent_id') END=?
          AND CASE WHEN json_valid(j.policy_json) THEN json_extract(j.policy_json,'$.workforce_revision') END=?
          AND COALESCE(d.role,'specialist')=? ORDER BY j.updated DESC,j.rowid DESC LIMIT ?""",
        (proposal["workforce_id"], proposal["agent_id"], revision, proposal["agent_role"], limit)).fetchall()


def _groups(db, rows):
    ids = json.dumps([row["id"] for row in rows])
    incomplete = unreported_usage_tasks(db, (row["id"] for row in rows))
    usage = defaultdict(list)
    for row in db.execute("""SELECT task_id,provider,model,input_tokens,output_tokens FROM usage
            WHERE task_id IN (SELECT value FROM json_each(?))""", (ids,)):
        usage[row["task_id"]].append(row)
    ratings = {row["task_id"]: row["rating"] for row in db.execute(
        "SELECT task_id,rating FROM task_learning WHERE task_id IN (SELECT value FROM json_each(?))", (ids,))}
    groups = defaultdict(list)
    versions = {}
    for row in rows:
        if row["id"] in incomplete:
            continue
        try:
            policy = json.loads(row["policy_json"] or "{}")
            tools = policy["specialist_tools"]
            model = policy["specialist_model"]
            connection = policy["specialist_connection_id"]
            binding = policy["settings_binding"]
            if (not isinstance(binding, dict) or type(binding.get("version")) is not int or binding["version"] != 1
                    or not isinstance(binding.get("provider"), str) or not 0 < len(binding["provider"]) <= 200
                    or re.search(r"[\x00-\x1f\x7f]", binding["provider"])
                    or not isinstance(binding.get("endpoint_sha256"), str)
                    or not re.fullmatch(r"[0-9a-f]{64}", binding["endpoint_sha256"])):
                continue
            if (not isinstance(tools, list) or any(not isinstance(t, str) or t not in _TOOLS for t in tools)
                    or len(set(tools)) != len(tools) or len(tools) > 4
                    or (model is not None and (not isinstance(model, str) or not model or len(model) > 200))
                    or connection is not None):
                continue
            assignment = assignment_fingerprint(db, row, policy, versions)
            if assignment is None:
                continue
            records = usage[row["id"]]
            routes = {(u["provider"], u["model"]) for u in records}
            if (len(routes) != 1 or not all(isinstance(v, str) and v for v in next(iter(routes)))
                    or any(not isinstance(u["input_tokens"], int) or not isinstance(u["output_tokens"], int)
                           or u["input_tokens"] < 0 or u["output_tokens"] < 0 for u in records)):
                continue
            tokens = sum(u["input_tokens"] + u["output_tokens"] for u in records)
            if tokens <= 0:
                continue
            duration = None
            if row["started"] is not None and row["finished"] is not None:
                elapsed = float(row["finished"]) - float(row["started"])
                if math.isfinite(elapsed) and elapsed >= 0:
                    duration = elapsed
            rating = ratings.get(row["id"])
            if not isinstance(rating, int) or not 1 <= rating <= 5:
                rating = None
            key = (next(iter(routes)), tuple(sorted(tools)), model, assignment,
                   (binding["provider"], binding["endpoint_sha256"]))
            groups[key].append({"id": row["id"], "failed": row["state"] == "failed",
                                "duration": duration, "rating": rating, "tokens": tokens})
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return groups


def _metrics(rows):
    ratings = [r["rating"] for r in rows if r["rating"] is not None]
    durations = [r["duration"] for r in rows if r["duration"] is not None]
    return {"settled_tasks": len(rows), "failed_tasks": sum(r["failed"] for r in rows),
            "rating_count": len(ratings), "average_user_rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
            "duration_samples": len(durations), "average_duration_seconds": round(sum(durations) / len(durations), 2) if durations else None,
            "provider_reported_token_samples": len(rows),
            "average_provider_reported_tokens": round(sum(r["tokens"] for r in rows) / len(rows)) if rows else None}


def matched_candidate_comparison(db, proposal: dict, candidate_revision: str) -> dict:
    """Match equal counts within each verified assignment, route and specialist scope.

    The newest observations in each stratum are used. Matching controls only
    recorded fields and cannot establish causation or equivalent task difficulty.
    """
    result = {"status": "unavailable", "matched_per_side": 0, "baseline_excluded": 0,
              "candidate_excluded": 0, "baseline": None, "candidate": None, "deltas": None,
              "sample_sha256": None, "review_sha256": None}
    baseline = _rows(db, proposal, proposal["source_revision"], 500)
    if _digest([row["id"] for row in baseline]) != proposal["evidence"].get("sampled_task_ids_sha256"):
        return result
    candidate = _rows(db, proposal, candidate_revision, 100)
    return compare_revision_rows(db, baseline, candidate)


def _matched_rows(db, baseline, candidate):
    left, right = _groups(db, baseline), _groups(db, candidate)
    return _match_groups(left, right)


def _match_groups(left, right):
    matched_left, matched_right, review_rows = [], [], []
    for key in left:
        count = min(len(left[key]), len(right.get(key, [])))
        matched_left.extend(left[key][:count])
        matched_right.extend(right.get(key, [])[:count])
        if count:
            review_rows.append([key, left[key][:count], right[key][:count]])
    return matched_left, matched_right, review_rows


def _coverage_counts(rows, groups, other):
    eligible = sum(len(group) for group in groups.values())
    return {"unusable_metadata": len(rows) - eligible,
            "no_matching_scope": sum(len(group) for key, group in groups.items() if not other.get(key)),
            "surplus_in_scope": sum(max(0, len(group) - len(other[key]))
                                    for key, group in groups.items() if other.get(key))}


def compare_revision_rows(db, baseline, candidate):
    """Compare already bounded, exact-revision cohorts without executing work."""
    result = {"status": "unavailable", "matched_per_side": 0, "baseline_excluded": 0,
              "candidate_excluded": 0, "baseline": None, "candidate": None, "deltas": None,
              "sample_sha256": None, "review_sha256": None}
    left, right = _groups(db, baseline), _groups(db, candidate)
    matched_left, matched_right, review_rows = _match_groups(left, right)
    count = len(matched_left)
    result.update(status="insufficient" if count < 3 else "matched", matched_per_side=count,
                  baseline_excluded=len(baseline) - count, candidate_excluded=len(candidate) - count)
    if count < 3:
        result["coverage"] = {"left": _coverage_counts(baseline, left, right),
                              "right": _coverage_counts(candidate, right, left)}
        return result
    before, after = _metrics(matched_left), _metrics(matched_right)

    def delta(field, samples):
        if before[samples] < 3 or after[samples] < 3:
            return None
        return round(after[field] - before[field], 2)

    review_digest = hashlib.sha256(json.dumps(review_rows, sort_keys=True, ensure_ascii=False,
                                              separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    result.update(baseline=before, candidate=after, review_sha256=review_digest, sample_sha256=_digest(
        [r["id"] for r in matched_left] + ["candidate"] + [r["id"] for r in matched_right]),
        deltas={"failure_rate": round((after["failed_tasks"] - before["failed_tasks"]) / count, 4),
                "owner_rating": delta("average_user_rating", "rating_count"),
                "duration_seconds": delta("average_duration_seconds", "duration_samples"),
                "provider_tokens": delta("average_provider_reported_tokens", "provider_reported_token_samples")})
    return result
