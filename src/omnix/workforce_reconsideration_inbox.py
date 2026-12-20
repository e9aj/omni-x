"""Bounded discovery of historical insufficient-evidence rejections.

Listing does not remeasure or reopen proposals. The existing reconsideration
review verifies current evidence and the exact instruction on explicit request.
"""
import json
import re

ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")
HASH = re.compile(r"[0-9a-f]{64}\Z")
WORKFORCE_REVIEW_INDEXES = {
    "idx_workforce_rejected_page": "CREATE INDEX IF NOT EXISTS idx_workforce_rejected_page ON workforce_improvement_proposals(state,created DESC,id DESC)",
    "idx_events_task_history": "CREATE INDEX IF NOT EXISTS idx_events_task_history ON events(task_id,id DESC)",
}
_PAGE = """SELECT id,workforce_id,agent_role,source_revision,signal,created,evidence_json
    FROM workforce_improvement_proposals WHERE state='rejected'"""
_ORDER = " ORDER BY created DESC,id DESC LIMIT ?"
_OLDER = " AND (created,id) < (?,?)"
_EVENT = """SELECT id,kind,detail FROM events WHERE task_id=? AND kind IN
    ('workforce_improvement_rejected','workforce_improvement_withdrawn','workforce_improvement_approved',
     'workforce_improvement_applied','workforce_improvement_rolled_back','workforce_improvement_reopened')
    ORDER BY id DESC LIMIT 1"""


def reconsideration_inbox(store, before=None, limit=20):
    if type(limit) is not int or not 1 <= limit <= 20 or (before is not None and
            (not isinstance(before, str) or not ID.fullmatch(before))):
        raise ValueError("Invalid reconsideration inbox cursor or limit.")
    with store._lock:
        cursor = None
        if before:
            cursor = store.db.execute("SELECT created,id FROM workforce_improvement_proposals WHERE id=? AND state='rejected'", (before,)).fetchone()
            if not cursor:
                raise ValueError("Rejection cursor changed; reload the first page.")
        query = _PAGE + (_OLDER if cursor else "") + _ORDER
        parameters = (cursor["created"], cursor["id"], limit + 1) if cursor else (limit + 1,)
        rows = store.db.execute(query, parameters).fetchall()
        entries = []
        for row in rows[:limit]:
            event = store.db.execute(_EVENT, (row["id"],)).fetchone()
            try:
                detail = json.loads(event["detail"]) if event else {}
                evidence = json.loads(row["evidence_json"])
            except (ValueError, TypeError):
                continue
            if (not event or event["kind"] != "workforce_improvement_rejected" or not isinstance(detail, dict)
                    or detail.get("reason_category") != "insufficient_evidence" or not isinstance(evidence, dict)
                    or detail.get("evidence_sha256") != store._improvement_evidence_sha256(evidence)
                    or not ID.fullmatch(row["id"]) or not ID.fullmatch(row["workforce_id"])
                    or not HASH.fullmatch(row["source_revision"]) or row["signal"] not in
                    {"repeated_failures", "retry_pressure", "low_user_ratings", "token_regression"}):
                continue
            entries.append({"id": row["id"], "workforce_id": row["workforce_id"], "role": row["agent_role"],
                            "source_revision": row["source_revision"], "signal": row["signal"],
                            "rejection_event_id": event["id"], "evidence_sha256": detail["evidence_sha256"]})
        return {"entries": entries, "older_cursor": rows[limit - 1]["id"] if len(rows) > limit else None,
                "scanned_count": min(len(rows), limit)}
