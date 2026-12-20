"""Bounded, observational token regression evidence for one specialist revision."""
import hashlib
import json
import math
import re

from .usage_evidence import unreported_usage_tasks


def valid_token_regression(value):
    """Validate the exact metadata schema before returning a saved audit event."""
    keys = {"older_tasks", "recent_tasks", "older_average_tokens", "recent_average_tokens",
            "older_failed", "recent_failed", "older_average_rating", "recent_average_rating",
            "sample_sha256", "route_sha256"}
    if not isinstance(value, dict) or set(value) != keys:
        return False
    if any(type(value[key]) is not int or value[key] != 3 for key in ("older_tasks", "recent_tasks")):
        return False
    if any(type(value[key]) is not int or not 0 <= value[key] <= 3 for key in ("older_failed", "recent_failed")):
        return False
    for key in ("older_average_tokens", "recent_average_tokens", "older_average_rating", "recent_average_rating"):
        number = value[key]
        if type(number) not in (int, float) or not math.isfinite(number) or number <= 0:
            return False
        if key.endswith("rating") and not 1 <= number <= 5:
            return False
    return all(isinstance(value[key], str) and re.fullmatch(r"[0-9a-f]{64}", value[key])
               for key in ("sample_sha256", "route_sha256"))


def token_regression_evidence(db, rows):
    """Compare the latest three settled outcomes with the preceding three.

    Callers supply rows for one exact team, agent, role and revision, newest
    first. Missing usage, mixed routes or missing ratings prevent inference.
    """
    if len(rows) < 6:
        return None
    sample = rows[:6]
    ids = [row["id"] for row in sample]
    if len(set(ids)) != 6 or unreported_usage_tasks(db, ids):
        return None
    encoded = json.dumps(ids, separators=(",", ":"))
    ratings = {row["task_id"]: row["rating"] for row in db.execute(
        "SELECT task_id,rating FROM task_learning WHERE task_id IN (SELECT value FROM json_each(?))",
        (encoded,))}
    if any(type(ratings.get(ident)) is not int or not 1 <= ratings[ident] <= 5 for ident in ids):
        return None
    totals, routes = {}, set()
    for usage in db.execute("""SELECT task_id,provider,model,input_tokens,output_tokens FROM usage
                                WHERE task_id IN (SELECT value FROM json_each(?))""", (encoded,)):
        if (not isinstance(usage["provider"], str) or not usage["provider"]
                or not isinstance(usage["model"], str) or not usage["model"]
                or any(type(usage[key]) is not int or not 0 <= usage[key] <= 2_147_483_647
                       for key in ("input_tokens", "output_tokens"))):
            return None
        tokens = int(usage["input_tokens"]) + int(usage["output_tokens"])
        if tokens <= 0:
            return None
        routes.add((usage["provider"], usage["model"]))
        totals[usage["task_id"]] = totals.get(usage["task_id"], 0) + tokens
    if len(routes) != 1 or len(totals) != 6:
        return None
    older, recent = ids[3:], ids[:3]
    before, after = sum(totals[i] for i in older), sum(totals[i] for i in recent)
    old_failed = sum(row["state"] == "failed" for row in sample[3:])
    new_failed = sum(row["state"] == "failed" for row in sample[:3])
    old_rating, new_rating = sum(ratings[i] for i in older), sum(ratings[i] for i in recent)
    # Require both a relative and an absolute increase, without worse
    # observed quality. This is a review signal, not evidence of causation.
    if after * 4 < before * 5 or after - before < 600 or new_failed > old_failed or new_rating < old_rating:
        return None
    digest = lambda value: hashlib.sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()
    return {"older_tasks": 3, "recent_tasks": 3,
            "older_average_tokens": round(before / 3, 2), "recent_average_tokens": round(after / 3, 2),
            "older_failed": old_failed, "recent_failed": new_failed,
            "older_average_rating": round(old_rating / 3, 2), "recent_average_rating": round(new_rating / 3, 2),
            "sample_sha256": digest([(row["id"], row["state"], totals[row["id"]], ratings[row["id"]]) for row in sample]),
            "route_sha256": digest(sorted(routes))}
