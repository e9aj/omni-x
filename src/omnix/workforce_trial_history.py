"""Bounded append-only Workforce trial lineage. Events contain no prompt text."""
import hashlib
import json
import re

MAX_ATTEMPTS = 3


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def lineage(store, proposal_id):
    rows = store.db.execute("""SELECT kind,detail FROM events WHERE task_id=?
        AND kind IN ('workforce_trial_created','workforce_trial_retired') ORDER BY id LIMIT ?""",
        (proposal_id, MAX_ATTEMPTS * 2 + 1)).fetchall()
    if len(rows) > MAX_ATTEMPTS * 2:
        raise ValueError("Trial history exceeds the review limit")
    attempts, active, previous = [], None, None
    try:
        for row in rows:
            item = json.loads(row["detail"])
            if not isinstance(item, dict):
                raise ValueError
            if row["kind"] == "workforce_trial_created":
                if (active is not None or len(attempts) >= MAX_ATTEMPTS or item.get("proposal_id") != proposal_id
                        or not isinstance(item.get("trial_id"), str)
                        or not re.fullmatch(r"[0-9a-f-]{36}", item["trial_id"])
                        or item.get("previous_retirement_sha256") != previous
                        or not isinstance(item.get("jobs"), dict) or set(item["jobs"]) != {"baseline", "candidate"}
                        or any(not isinstance(j, str) or not re.fullmatch(r"[0-9a-f-]{36}", j) for j in item["jobs"].values())
                        or len(set(item["jobs"].values())) != 2
                        or any(a["receipt"]["trial_id"] == item["trial_id"] for a in attempts)):
                    raise ValueError
                active = item
                attempts.append({"receipt": item, "retirement": None})
            else:
                if (active is None or set(item) != {"trial_id", "snapshot_sha256", "reason"}
                        or item["trial_id"] != active["trial_id"]
                        or item["reason"] not in {"incomplete_evidence", "superseded_evidence"}
                        or not isinstance(item["snapshot_sha256"], str)
                        or not re.fullmatch(r"[0-9a-f]{64}", item["snapshot_sha256"])):
                    raise ValueError
                attempts[-1]["retirement"] = item
                previous = digest(item)
                active = None
    except (ValueError, TypeError, KeyError):
        raise ValueError("Trial history is invalid; owner review is required") from None
    return attempts, active, previous
