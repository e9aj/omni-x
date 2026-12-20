"""Append-only correction of a reviewed second-case quality rating."""
import json
import re
import time

from .workforce_trial_history import digest

MAX_CORRECTIONS = 20


def corroboration_rating_history(store, proposal_id, original):
    if not isinstance(original, dict) or set(original) != {"snapshot_sha256", "ratings"}:
        raise ValueError("The original corroboration rating is invalid.")
    def valid_ratings(value):
        return (isinstance(value, dict) and set(value) == {"baseline", "candidate"}
                and all(type(n) is int and 1 <= n <= 5 for n in value.values()))
    if (not isinstance(original["snapshot_sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", original["snapshot_sha256"]) or not valid_ratings(original["ratings"])):
        raise ValueError("The original corroboration rating is invalid.")
    rows = store.db.execute("""SELECT id,detail FROM events WHERE task_id=?
        AND kind='workforce_corroboration_rating_corrected' ORDER BY id LIMIT ?""",
                            (proposal_id, MAX_CORRECTIONS + 1)).fetchall()
    if len(rows) > MAX_CORRECTIONS:
        raise ValueError("Corroboration rating history exceeds the review limit.")
    previous = {"event_id": None, "sha256": digest(original), "ratings": original["ratings"], "corrections": 0}
    try:
        for index, row in enumerate(rows):
            item = json.loads(row["detail"])
            if (not isinstance(item, dict) or set(item) != {"snapshot_sha256", "ratings", "reason", "previous_event_id", "previous_sha256", "review_sha256"}
                    or item["snapshot_sha256"] != original["snapshot_sha256"]
                    or item["previous_event_id"] != previous["event_id"] or item["previous_sha256"] != previous["sha256"]
                    or not valid_ratings(item["ratings"]) or item["ratings"] == previous["ratings"]
                    or not isinstance(item["reason"], str) or not 20 <= len(item["reason"]) <= 500
                    or item["review_sha256"] != digest({k: v for k, v in item.items() if k != "review_sha256"})):
                raise ValueError
            previous = {"event_id": row["id"], "sha256": digest(item), "ratings": item["ratings"], "corrections": index + 1}
    except (ValueError, TypeError, KeyError):
        raise ValueError("Corroboration rating history is invalid.") from None
    return previous


def correct_corroboration_rating(service, ident, body):
    from .store import _LEARNING_SECRET_MARKERS
    from .workforce_corroboration import _events, _primary, _receipt_summary, _verify_receipt

    action = body.get("action")
    fields = {"action", "ratings", "reason"}
    if action == "rating_correction_save":
        fields |= {"review_sha256", "confirmed"}
    if (action not in {"rating_correction_preview", "rating_correction_save"} or set(body) != fields
            or not isinstance(body["ratings"], dict) or set(body["ratings"]) != {"baseline", "candidate"}
            or any(type(n) is not int or not 1 <= n <= 5 for n in body["ratings"].values())
            or not isinstance(body["reason"], str) or not 20 <= len(body["reason"].strip()) <= len(body["reason"]) <= 500
            or any(ord(c) < 32 for c in body["reason"]) or _LEARNING_SECRET_MARKERS.search(body["reason"])
            or action == "rating_correction_save" and (body["confirmed"] is not True
                or not isinstance(body["review_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", body["review_sha256"]))):
        raise ValueError("A bounded, explicitly reviewed rating correction is required.")
    store = service.store
    with store._lock:
        store.db.execute("BEGIN IMMEDIATE" if action == "rating_correction_save" else "BEGIN")
        try:
            proposal, primary = _primary(store, ident)
            records = _events(store, ident)
            receipt, original = records.get("created"), records.get("rated")
            if (proposal["state"] != "pending" or store._current_improvement_evidence(proposal) != proposal["evidence"]
                    or not receipt or not original or "retired" in records
                    or receipt["primary_review_sha256"] != primary["review_sha256"]):
                raise ValueError("The current pending corroboration is unavailable.")
            _verify_receipt(store, receipt, proposal)
            summary = _receipt_summary(store, receipt)
            snapshot = digest({k: summary[k] for k in ("trial_id", "review_sha256", "sides")})
            if (original["snapshot_sha256"] != snapshot or any(s["state"] != "completed" or not s["result_sha256"]
                    or s["reported_tokens"] is None for s in summary["sides"].values())):
                raise ValueError("The rated corroboration evidence changed.")
            history = corroboration_rating_history(store, ident, original)
            if history["corrections"] >= MAX_CORRECTIONS or body["ratings"] == history["ratings"]:
                raise ValueError("The correction is unchanged or the correction limit was reached.")
            detail = {"snapshot_sha256": snapshot, "ratings": body["ratings"], "reason": body["reason"].strip(),
                      "previous_event_id": history["event_id"], "previous_sha256": history["sha256"]}
            detail["review_sha256"] = digest(detail)
            review = detail | {"previous_ratings": history["ratings"], "corrections": history["corrections"]}
            if action == "rating_correction_save":
                if body["review_sha256"] != detail["review_sha256"]:
                    raise ValueError("The rating correction changed; preview it again.")
                store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'workforce_corroboration_rating_corrected',?,?)",
                                 (ident, json.dumps(detail, sort_keys=True), time.time()))
            store.db.commit()
        except Exception:
            store.db.rollback()
            raise
    return {"review": review, "recorded": action == "rating_correction_save", "policy_changed": False}
