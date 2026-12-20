"""Append-only owner corrections for a controlled trial's quality ratings."""
import json
import re
import time

from .workforce_trial_history import digest

MAX_CORRECTIONS = 20
_HASH = re.compile(r"[0-9a-f]{64}")


def _ratings(value):
    return (isinstance(value, dict) and set(value) == {"baseline", "candidate"}
            and all(type(n) is int and 1 <= n <= 5 for n in value.values()))


def rating_history(store, trial_id):
    """Read and validate the original rating and every correction in order."""
    rows = store.db.execute("""SELECT id,kind,detail FROM events WHERE task_id=?
        AND kind IN ('workforce_trial_rated','workforce_trial_rating_corrected') ORDER BY id LIMIT ?""",
                            (trial_id, MAX_CORRECTIONS + 2)).fetchall()
    if not rows:
        return None
    if len(rows) > MAX_CORRECTIONS + 1:
        raise ValueError("Trial rating history exceeds the review limit.")
    previous = None
    try:
        for index, row in enumerate(rows):
            item = json.loads(row["detail"])
            if not isinstance(item, dict) or not _ratings(item.get("ratings")):
                raise ValueError
            if index == 0:
                if (row["kind"] != "workforce_trial_rated" or set(item) != {"snapshot_sha256", "ratings"}
                        or not isinstance(item["snapshot_sha256"], str) or not _HASH.fullmatch(item["snapshot_sha256"])):
                    raise ValueError
            else:
                if (row["kind"] != "workforce_trial_rating_corrected" or set(item) != {
                        "snapshot_sha256", "ratings", "previous_event_id", "previous_sha256", "reason", "review_sha256"}
                        or item["snapshot_sha256"] != previous["snapshot_sha256"]
                        or item["previous_event_id"] != previous["event_id"] or item["previous_sha256"] != previous["sha256"]
                        or item["ratings"] == previous["ratings"] or not isinstance(item["reason"], str)
                        or not 20 <= len(item["reason"]) <= 500
                        or item["review_sha256"] != digest({k: v for k, v in item.items() if k != "review_sha256"})):
                    raise ValueError
            previous = {"event_id": row["id"], "snapshot_sha256": item["snapshot_sha256"],
                        "ratings": item["ratings"], "sha256": digest(item), "corrections": index}
    except (KeyError, TypeError, ValueError):
        raise ValueError("Trial rating history is invalid; owner review is required.") from None
    return previous


def review_rating_correction(service, proposal_id, body):
    from .store import _LEARNING_SECRET_MARKERS
    from .workforce_trial import _summary, _hash
    from .workforce_trial_history import lineage

    action = body.get("action") if isinstance(body, dict) else None
    fields = {"action", "ratings", "reason"}
    if action == "rating_correction_save":
        fields |= {"review_sha256", "confirmed"}
    if (action not in {"rating_correction_preview", "rating_correction_save"} or set(body) != fields
            or not _ratings(body["ratings"]) or not isinstance(body["reason"], str)
            or not 20 <= len(body["reason"].strip()) <= len(body["reason"]) <= 500
            or "\x00" in body["reason"] or _LEARNING_SECRET_MARKERS.search(body["reason"])
            or action == "rating_correction_save" and (body["confirmed"] is not True
                or not isinstance(body["review_sha256"], str) or not _HASH.fullmatch(body["review_sha256"]))):
        raise ValueError("A bounded non-sensitive reason and explicit rating review are required.")
    store = service.store
    with store._lock:
        db = store.db
        db.execute("BEGIN IMMEDIATE" if action == "rating_correction_save" else "BEGIN")
        try:
            proposal = store.workforce_improvement_proposal(proposal_id)
            _, receipt, _ = lineage(store, proposal_id)
            if (not proposal or proposal["state"] != "pending" or not receipt
                    or store._current_improvement_evidence(proposal) != proposal["evidence"]
                    or receipt["source_revision"] != proposal["source_revision"]
                    or receipt["evidence_sha256"] != proposal["evidence_sha256"]):
                raise ValueError("Only a current pending proposal can correct trial ratings.")
            summary = _summary(store, proposal_id)
            history = rating_history(store, receipt["trial_id"])
            snapshot = _hash({k: summary[k] for k in ("trial_id", "review_sha256", "sides")})
            if (not history or history["snapshot_sha256"] != snapshot or history["corrections"] >= MAX_CORRECTIONS
                    or any(side["state"] != "completed" or not side["result_sha256"] or side["reported_tokens"] is None
                           for side in summary["sides"].values()) or history["ratings"] == body["ratings"]):
                raise ValueError("The rated results changed, the correction is unchanged or history is full.")
            review = {"proposal_id": proposal_id, "trial_id": receipt["trial_id"], "snapshot_sha256": snapshot,
                      "previous_event_id": history["event_id"], "previous_sha256": history["sha256"],
                      "previous_ratings": history["ratings"], "ratings": body["ratings"], "reason": body["reason"].strip()}
            review["review_sha256"] = digest(review)
            if action == "rating_correction_save":
                if body["review_sha256"] != review["review_sha256"]:
                    raise ValueError("Trial rating evidence changed; preview the correction again.")
                detail = {k: review[k] for k in ("snapshot_sha256", "ratings", "previous_event_id", "previous_sha256", "reason")}
                detail["review_sha256"] = digest(detail)
                db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'workforce_trial_rating_corrected',?,?)",
                           (receipt["trial_id"], json.dumps(detail, sort_keys=True), time.time()))
            db.commit()
        except Exception:
            db.rollback()
            raise
    return {"review": review, "recorded": action == "rating_correction_save", "policy_changed": False}
