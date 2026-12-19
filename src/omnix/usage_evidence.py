"""Identify tasks with incomplete provider usage without retaining response data."""
import json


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
    return {row["task_id"] for row in db.execute(
        "SELECT DISTINCT task_id FROM events WHERE kind='provider_usage_unavailable' "
        "AND task_id IN (SELECT value FROM json_each(?))", (json.dumps(ids),))}
