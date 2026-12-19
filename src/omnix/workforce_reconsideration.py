"""Owner-reviewed reconsideration of an insufficient-evidence rejection."""

import hashlib
import json
import re
import time


def _review(store, ident):
    from .store import _improved_specialist_prompt

    if not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f-]{36}", ident):
        raise ValueError("Invalid proposal identifier.")
    proposal = store.workforce_improvement_proposal(ident)
    if not proposal or proposal["state"] != "rejected":
        raise ValueError("Only a rejected proposal can be reconsidered.")
    event = store.db.execute("""SELECT id,kind,detail FROM events WHERE task_id=? AND kind IN
        ('workforce_improvement_rejected','workforce_improvement_withdrawn','workforce_improvement_approved',
         'workforce_improvement_applied','workforce_improvement_rolled_back','workforce_improvement_reopened')
        ORDER BY id DESC LIMIT 1""", (ident,)).fetchone()
    try:
        detail = json.loads(event["detail"]) if event else {}
    except (ValueError, TypeError):
        raise ValueError("The rejection history is invalid.") from None
    old = proposal["evidence"]
    old_hash = store._improvement_evidence_sha256(old)
    if (not event or event["kind"] != "workforce_improvement_rejected" or not isinstance(detail, dict)
            or detail.get("reason_category") != "insufficient_evidence" or detail.get("evidence_sha256") != old_hash):
        raise ValueError("Only an exact insufficient-evidence rejection can be reconsidered.")
    current = store._current_improvement_evidence(proposal)
    if (not current or not isinstance(old.get("settled_tasks"), int) or old["settled_tasks"] >= 500
            or current["settled_tasks"] <= old["settled_tasks"]
            or not old.get("sampled_task_ids_sha256")
            or current["sampled_task_ids_sha256"] == old["sampled_task_ids_sha256"]):
        raise ValueError("New qualifying settled outcomes on the same revision are required.")
    team = store.db.execute("SELECT name,definition_json FROM workforce WHERE id=?", (proposal["workforce_id"],)).fetchone()
    definition = json.loads(team["definition_json"])
    members = [m for m in definition.get("tasks", []) if isinstance(m, dict) and
               m.get("agent_id") == proposal["agent_id"] and m.get("role") == proposal["agent_role"]]
    if (len(members) != 1 or _improved_specialist_prompt(members[0], proposal["signal"],
            definition.get("shared_context", "")) != proposal["proposed_instruction"]):
        raise ValueError("The exact proposed instruction could not be verified.")
    review = {"proposal_id": ident, "workforce_id": proposal["workforce_id"],
              "source_revision": proposal["source_revision"], "rejection_event_id": event["id"],
              "previous_evidence": old, "current_evidence": current, "previous_evidence_sha256": old_hash,
              "current_evidence_sha256": store._improvement_evidence_sha256(current),
              "instruction_sha256": hashlib.sha256(proposal["proposed_instruction"].encode()).hexdigest()}
    review["review_sha256"] = store._improvement_evidence_sha256(review)
    return review


def reconsider_workforce_proposal(store, ident, body=None):
    if body is not None and (not isinstance(body, dict) or set(body) != {"review_sha256", "confirmed"}
            or body["confirmed"] is not True or not isinstance(body["review_sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", body["review_sha256"])):
        raise ValueError("Exact reconsideration review and confirmation are required.")
    with store._lock:
        store.db.execute("BEGIN IMMEDIATE" if body is not None else "BEGIN")
        try:
            review = _review(store, ident)
            if body is not None:
                if review["review_sha256"] != body["review_sha256"]:
                    raise ValueError("The reconsideration evidence changed; review it again.")
                now = time.time()
                changed = store.db.execute("""UPDATE workforce_improvement_proposals
                    SET state='pending',evidence_json=?,updated=? WHERE id=? AND state='rejected'""",
                    (json.dumps(review["current_evidence"], sort_keys=True), now, ident)).rowcount
                if changed != 1:
                    raise ValueError("The proposal is no longer rejected.")
                store._record_improvement_event(ident, "reopened", {
                    "evidence": review["current_evidence"], "evidence_sha256": review["current_evidence_sha256"],
                    "previous_evidence_sha256": review["previous_evidence_sha256"], "approval_revoked": False}, now)
            store.db.commit()
        except Exception:
            store.db.rollback()
            raise
    return {"review": review, "reopened": body is not None, "policy_changed": False}
