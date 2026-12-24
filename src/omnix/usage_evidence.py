"""Identify tasks with incomplete provider usage without retaining response data."""
import json
import math

USAGE_EVIDENCE_INDEXES = {
    "idx_events_missing_usage": "CREATE INDEX IF NOT EXISTS idx_events_missing_usage ON events(task_id) WHERE kind='provider_usage_unavailable'",
    "idx_usage_missing_pair": "CREATE INDEX IF NOT EXISTS idx_usage_missing_pair ON usage(task_id) WHERE input_tokens=0 AND output_tokens=0",
}


def reported_usage(usage: object) -> tuple[int, int] | None:
    """Accept only a complete, bounded provider-reported token pair."""
    if not isinstance(usage, dict):
        return None
    values = (usage.get("prompt_tokens"), usage.get("completion_tokens"))
    if any(type(value) is not int or not 0 <= value <= 2_147_483_647 for value in values):
        return None
    return values if any(values) else None


def unreported_usage_tasks(db, task_ids) -> set[str]:
    """Exclude whole tasks when any provider turn lacked reliable usage."""
    ids = list(task_ids)
    if not ids:
        return set()
    # Older versions stored missing usage as a zero pair. A task with one
    # such turn and one measured turn is still incomplete.
    return {row["task_id"] for row in db.execute(
        "WITH selected AS (SELECT value FROM json_each(?)) "
        "SELECT task_id FROM events WHERE kind='provider_usage_unavailable' AND task_id IN selected "
        "UNION SELECT task_id FROM usage WHERE input_tokens=0 AND output_tokens=0 AND task_id IN selected",
        (json.dumps(ids),))}


def validated_usage_by_task(db, task_ids):
    """Return complete provider measurements only, with bounded read volume.

    A malformed turn invalidates its entire task. A task spanning multiple
    routes is unsuitable for a single-route comparison.
    """
    ids = sorted(set(task_ids))
    if not ids or len(ids) > 20_000:
        return {}
    invalid = unreported_usage_tasks(db, ids)
    rows = db.execute(
        "SELECT task_id,provider,model,input_tokens,output_tokens FROM usage "
        "WHERE task_id IN (SELECT value FROM json_each(?)) LIMIT 100001",
        (json.dumps(ids),)).fetchall()
    if len(rows) > 100_000:
        return {}
    result = {}
    for row in rows:
        task = row["task_id"]
        pair = (row["input_tokens"], row["output_tokens"])
        route = (row["provider"], row["model"])
        if (any(type(n) is not int or not 0 <= n <= 2_147_483_647 for n in pair)
                or not any(pair) or not all(isinstance(v, str) and 0 < len(v) <= 200
                                            and not any(ord(c) < 32 or ord(c) == 127 for c in v) for v in route)):
            invalid.add(task)
            continue
        if task not in result:
            result[task] = {"tokens": 0, "route": route}
        if result[task]["route"] != route:
            invalid.add(task)
        result[task]["tokens"] += sum(pair)
    return {task: value for task, value in result.items() if task not in invalid}


def measured_duration(started, finished):
    """Missing, malformed or reversed timestamps cannot establish elapsed time."""
    if any(type(value) not in (int, float) or not math.isfinite(value) for value in (started, finished)):
        return None
    elapsed = finished - started
    return elapsed if math.isfinite(elapsed) and elapsed >= 0 else None
