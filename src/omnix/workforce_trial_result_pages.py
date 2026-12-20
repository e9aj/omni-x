"""Bounded, snapshot-bound local display of controlled trial results."""
import re

PAGE = 2000
MAX_RESULT = 64_000
INLINE = 4000


def result_material(store, summary, expected=None, side=None, offset=None):
    from .store import _LEARNING_SECRET_MARKERS
    from .workforce_trial import _hash

    if not summary.get("sides") or any(
            item["state"] != "completed" or not item["result_sha256"] or item["reported_tokens"] is None
            for item in summary["sides"].values()):
        raise ValueError("Both completed results and reported usage are required.")
    snapshot = _hash({key: summary[key] for key in ("trial_id", "review_sha256", "sides")})
    if expected is not None and expected != snapshot:
        raise ValueError("Trial results changed; review them again.")
    results = {}
    for name in ("baseline", "candidate"):
        item = summary["sides"][name]
        row = store.db.execute("SELECT CASE WHEN length(CAST(result AS BLOB))<=? THEN result ELSE NULL END AS result FROM jobs WHERE id=?",
                               (MAX_RESULT * 4, item["job_id"])).fetchone()
        value = row["result"] if row else None
        if (not isinstance(value, str) or len(value) > MAX_RESULT or "\x00" in value
                or _LEARNING_SECRET_MARKERS.search(value) or _hash(value) != item["result_sha256"]):
            raise ValueError("A trial result cannot be safely displayed.")
        results[name] = value
    lengths = {name: len(value) for name, value in results.items()}
    if side is not None:
        if (not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)
                or side not in results or type(offset) is not int or offset < 0 or offset % PAGE
                or offset >= lengths[side]):
            raise ValueError("Invalid trial result page.")
        end = min(offset + PAGE, lengths[side])
        return {"snapshot_sha256": snapshot, "side": side, "offset": offset, "text": results[side][offset:end],
                "total_characters": lengths[side], "next_offset": end if end < lengths[side] else None}
    return {"snapshot_sha256": snapshot, "result_lengths": lengths,
            "results": results if max(lengths.values()) <= INLINE else None}
