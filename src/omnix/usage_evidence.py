"""Identify tasks with incomplete provider usage without retaining response data."""
import json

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
