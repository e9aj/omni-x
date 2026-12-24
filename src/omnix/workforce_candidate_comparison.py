"""Read-only historical evidence for an exactly equivalent proposed procedure.

Workforce saves deliberately add a fresh internal revision token. Compare full
saved definitions with only that token removed, and bind observations to the
actual historical revision. No candidate execution or instruction changes occur.
"""
from __future__ import annotations

import hashlib
import json
import math
from .usage_evidence import unreported_usage_tasks


def _revision(name: str, definition: str) -> str:
    return hashlib.sha256(json.dumps([name, definition], ensure_ascii=True,
                                     separators=(",", ":")).encode()).hexdigest()


def _definition(raw: str) -> dict:
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("invalid saved definition")
    value.pop("_omnix_revision_token", None)
    return value


def _canonical(value: dict) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def _observations(db, proposal: dict, revision: str) -> dict | None:
    rows = db.execute("""SELECT j.id,j.state,j.started,j.finished FROM jobs j
        LEFT JOIN delegations d ON d.child_job_id=j.id
        WHERE j.parent_job_id IS NOT NULL AND j.state IN ('completed','failed')
          AND CASE WHEN json_valid(j.policy_json) THEN json_extract(j.policy_json,'$.workforce_id') END=?
          AND CASE WHEN json_valid(j.policy_json) THEN json_extract(j.policy_json,'$.agent_id') END=?
          AND CASE WHEN json_valid(j.policy_json) THEN json_extract(j.policy_json,'$.workforce_revision') END=?
          AND COALESCE(d.role,'specialist')=?
        ORDER BY j.updated DESC,j.rowid DESC LIMIT 101""",
        (proposal["workforce_id"], proposal["agent_id"], revision, proposal["agent_role"])).fetchall()
    if not rows:
        return None
    truncated, rows = len(rows) > 100, rows[:100]
    ids = [row["id"] for row in rows]
    encoded_ids = json.dumps(ids, separators=(",", ":"))
    incomplete = unreported_usage_tasks(db, ids)
    ratings = [int(row["rating"]) for row in db.execute(
        "SELECT rating FROM task_learning WHERE rating BETWEEN 1 AND 5 AND task_id IN (SELECT value FROM json_each(?))",
        (encoded_ids,))]
    durations = []
    for row in rows:
        if row["started"] is not None and row["finished"] is not None:
            try:
                elapsed = float(row["finished"]) - float(row["started"])
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(elapsed) and elapsed >= 0:
                durations.append(elapsed)
    usage = {}
    invalid = set(incomplete)
    routes = set()
    for row in db.execute("""SELECT task_id,provider,model,input_tokens,output_tokens FROM usage
                             WHERE task_id IN (SELECT value FROM json_each(?))""", (encoded_ids,)):
        task_id = row["task_id"]
        if task_id in invalid:
            continue
        pair = (row["input_tokens"], row["output_tokens"])
        route = (row["provider"], row["model"])
        if (any(type(n) is not int or not 0 <= n <= 2_147_483_647 for n in pair)
                or not any(pair) or not all(isinstance(v, str) and 0 < len(v) <= 200 for v in route)):
            invalid.add(task_id)
            continue
        total, seen_routes = usage.setdefault(task_id, [0, set()])
        usage[task_id][0] = total + sum(pair)
        seen_routes.add(route)
        if len(seen_routes) != 1:
            invalid.add(task_id)
    for task_id in invalid:
        usage.pop(task_id, None)
    for _, seen_routes in usage.values():
        routes.update(seen_routes)
    reported = [total for total, _ in usage.values()]
    route = (hashlib.sha256(json.dumps(sorted(routes), separators=(",", ":")).encode()).hexdigest()
             if len(routes) == 1 else None)
    return {"settled_tasks": len(rows), "failed_tasks": sum(row["state"] == "failed" for row in rows),
            "rating_count": len(ratings), "average_user_rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
            "duration_samples": len(durations), "average_duration_seconds": round(sum(durations) / len(durations), 2) if durations else None,
            "provider_reported_token_samples": len(reported),
            "average_provider_reported_tokens": round(sum(reported) / len(reported)) if reported else None,
            "provider_model_fingerprint": route, "sample_sha256": hashlib.sha256(encoded_ids.encode()).hexdigest(),
            "sample_truncated": truncated}


def historical_candidate_comparison(db, proposal: dict, baseline_current: bool) -> dict:
    """Compare observed outcomes only when an equivalent historical team exists."""
    result = {"status": "not_applicable", "candidate_revision": None, "baseline": None, "candidate": None,
              "deltas": None, "token_route_comparable": False, "matched": None,
              "provenance": "historical_equivalent_definition_except_revision_token_no_execution"}
    if proposal["state"] not in {"pending", "approved"}:
        return result
    result["status"] = "stale_baseline"
    if not baseline_current:
        return result
    team_id, revision = proposal["workforce_id"], proposal["source_revision"]
    current = db.execute("SELECT name,definition_json FROM workforce WHERE id=?", (team_id,)).fetchone()
    if not current or _revision(current["name"], current["definition_json"]) != revision:
        return result
    versions = db.execute("""SELECT revision,name,definition_json FROM workforce_versions
                             WHERE team_id=? ORDER BY created DESC,rowid DESC LIMIT 501""", (team_id,)).fetchall()
    result["status"] = "unverifiable_history"
    if len(versions) > 500 or any(_revision(v["name"], v["definition_json"]) != v["revision"] for v in versions):
        return result
    source = next((v for v in versions if v["revision"] == revision and v["name"] == current["name"]), None)
    if not source:
        return result
    try:
        target = _definition(source["definition_json"])
        matches = [task for task in target.get("tasks", []) if isinstance(task, dict)
                   and task.get("agent_id") == proposal["agent_id"] and task.get("role") == proposal["agent_role"]]
        if len(matches) != 1 or not isinstance(proposal["proposed_instruction"], str):
            return result
        matches[0]["prompt"] = proposal["proposed_instruction"]
        expected = _canonical(target)
        equivalent = next((v for v in versions if v["revision"] != revision and v["name"] == source["name"]
                           and _canonical(_definition(v["definition_json"])) == expected), None)
    except (ValueError, TypeError, KeyError):
        return result
    if not equivalent:
        result["status"] = "no_historical_candidate"
        return result
    result["candidate_revision"] = equivalent["revision"]
    candidate = _observations(db, proposal, equivalent["revision"])
    if not candidate:
        result["status"] = "no_candidate_outcomes"
        return result
    baseline = proposal["evidence"]
    fields = ("settled_tasks", "failed_tasks", "rating_count", "average_user_rating", "duration_samples",
              "average_duration_seconds", "provider_reported_token_samples", "average_provider_reported_tokens")
    result["baseline"] = {field: baseline.get(field) for field in fields}
    result["candidate"] = {field: candidate[field] for field in (*fields, "sample_sha256", "sample_truncated")}

    def delta(field, count):
        before, after = baseline.get(field), candidate.get(field)
        if baseline.get(count, 0) < 3 or candidate.get(count, 0) < 3 or not isinstance(before, (int, float)) or not isinstance(after, (int, float)):
            return None
        return round(after - before, 2)

    comparable = (baseline.get("provider_model_fingerprint") is not None
                  and baseline["provider_model_fingerprint"] == candidate["provider_model_fingerprint"]
                  and baseline.get("provider_reported_token_samples") == baseline.get("settled_tasks")
                  and candidate["provider_reported_token_samples"] == candidate["settled_tasks"])
    failure_delta = None
    if baseline.get("settled_tasks", 0) >= 3 and candidate["settled_tasks"] >= 3:
        failure_delta = round(candidate["failed_tasks"] / candidate["settled_tasks"]
                              - baseline["failed_tasks"] / baseline["settled_tasks"], 4)
    result.update(status="observational", token_route_comparable=comparable, deltas={
        "failure_rate": failure_delta, "owner_rating": delta("average_user_rating", "rating_count"),
        "duration_seconds": delta("average_duration_seconds", "duration_samples"),
        "provider_tokens": delta("average_provider_reported_tokens", "provider_reported_token_samples") if comparable else None})
    from .workforce_matched_comparison import matched_candidate_comparison
    result["matched"] = matched_candidate_comparison(db, proposal, equivalent["revision"])
    return result
