"""Owner-reviewed retirement of incomplete trials. Never queues work."""
import json
import re
import time

from .goal_allowance_review import _quiescent_worker
from .workforce_trial_history import MAX_ATTEMPTS, digest, lineage


def retire_trial(service, ident, body):
    from .workforce_trial import _hash, _summarise_receipt

    if (not isinstance(body, dict) or body.get("action") not in ("retire_preview", "retire")
            or set(body) != ({"action"} if body["action"] == "retire_preview" else
                             {"action", "snapshot_sha256", "confirmed"})
            or body["action"] == "retire" and (body["confirmed"] is not True
                or not isinstance(body["snapshot_sha256"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", body["snapshot_sha256"]))):
        raise ValueError("Explicit trial retirement review is required")
    store = service.store
    with _quiescent_worker(service), store._lock:
        store.db.execute("BEGIN IMMEDIATE" if body["action"] == "retire" else "BEGIN")
        try:
            attempts, receipt, _ = lineage(store, ident)
            if not receipt or any(job in service._inflight for job in receipt["jobs"].values()):
                raise ValueError("Wait for the active trial workers to settle before retirement")
            summary = _summarise_receipt(store, receipt)
            proposal = store.workforce_improvement_proposal(ident)
            if not proposal or proposal["state"] != "pending":
                raise ValueError("The trial proposal is unavailable")
            superseded = (proposal["state"] == "pending" and
                          (receipt.get("source_revision") != proposal["source_revision"]
                           or receipt.get("evidence_sha256") != proposal["evidence_sha256"]
                           or (isinstance(summary.get("ratings"), dict) and summary["ratings"].get("snapshot_sha256")
                               != _hash({k: summary[k] for k in ("trial_id", "review_sha256", "sides")}))))
            incomplete = any(side["state"] != "completed" or side["result_sha256"] is None
                             or side["reported_tokens"] is None for side in summary["sides"].values())
            if summary["state"] == "running" or not (superseded or incomplete):
                raise ValueError("Only settled trials with incomplete or superseded evidence can be retired")
            reason = "superseded_evidence" if superseded else "incomplete_evidence"
            records = []
            for job_id in receipt["jobs"].values():
                job = store.db.execute("SELECT id,state,updated,policy_json,result,error FROM jobs WHERE id=?", (job_id,)).fetchone()
                if not job:
                    raise ValueError("The saved trial job is unavailable")
                # Bind even failed results and errors without returning their text.
                records.append(digest(dict(job)))
            snapshot = {"trial_id": receipt["trial_id"], "proposal_id": ident, "proposal_state": proposal["state"],
                        "evidence_sha256": proposal["evidence_sha256"], "summary": summary,
                        "attempt_count": len(attempts), "max_attempts": MAX_ATTEMPTS, "history_sha256": digest(attempts),
                        "job_records_sha256": digest(records), "reason": reason}
            snapshot["snapshot_sha256"] = digest(snapshot)
            if body["action"] == "retire":
                if body["snapshot_sha256"] != snapshot["snapshot_sha256"]:
                    raise ValueError("Trial evidence changed; review retirement again")
                detail = {"trial_id": receipt["trial_id"], "snapshot_sha256": snapshot["snapshot_sha256"],
                          "reason": reason}
                store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,'workforce_trial_retired',?,?)",
                                 (ident, json.dumps(detail, sort_keys=True), time.time()))
            store.db.commit()
        except Exception:
            store.db.rollback()
            raise
    return snapshot if body["action"] == "retire_preview" else {"state": "retired", "trial_id": receipt["trial_id"]}
