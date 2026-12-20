import json
import uuid

import pytest

from omnix.workforce_reconsideration_inbox import reconsideration_inbox
from omnix.workforce_reconsideration_inbox import _EVENT, _OLDER, _ORDER, _PAGE, WORKFORCE_REVIEW_INDEXES
from omnix.store import Store
from test_workforce_reconsideration import case, reject


def test_historical_rejections_page_without_reopening_or_reading_task_content(case):
    store, _, _, record, proposal = case
    reject(store, proposal)
    original = store.workforce_improvement_proposal(proposal["id"])
    ids = []
    base = original["created"] + 10
    with store.db:
        for i in range(4):
            ident, agent = str(uuid.uuid4()), str(uuid.uuid4())
            ids.append(ident)
            store.db.execute("""INSERT INTO workforce_improvement_proposals
                (id,workforce_id,agent_id,source_revision,agent_role,signal,proposed_instruction,evidence_json,state,created,updated)
                SELECT ?,workforce_id,?,source_revision,agent_role,signal,proposed_instruction,evidence_json,'rejected',?,?
                FROM workforce_improvement_proposals WHERE id=?""", (ident, agent, base + i, base + i, proposal["id"]))
            detail = {"evidence_sha256": original["evidence_sha256"],
                      "reason_category": "unsafe_instruction" if i == 2 else "insufficient_evidence"}
            store._record_improvement_event(ident, "rejected", detail, i + 10)
    first = reconsideration_inbox(store, limit=2)
    assert first["scanned_count"] == 2 and first["older_cursor"] == ids[2]
    assert [e["id"] for e in first["entries"]] == [ids[3]]
    second = reconsideration_inbox(store, first["older_cursor"], limit=2)
    assert [e["id"] for e in second["entries"]] == [ids[1], ids[0]]
    third = reconsideration_inbox(store, second["older_cursor"], limit=2)
    assert [e["id"] for e in third["entries"]] == [proposal["id"]] and third["older_cursor"] is None
    assert "Private" not in json.dumps([first, second, third])
    assert store.workforce_improvement_proposal(proposal["id"])["state"] == "rejected"
    with pytest.raises(ValueError):
        reconsideration_inbox(store, "invalid")
    with pytest.raises(ValueError):
        reconsideration_inbox(store, limit=21)


def test_mismatched_rejection_digest_is_not_listed(case):
    store, _, _, _, proposal = case
    reject(store, proposal)
    with store.db:
        store.db.execute("UPDATE workforce_improvement_proposals SET evidence_json='{}' WHERE id=?", (proposal["id"],))
    assert reconsideration_inbox(store)["entries"] == []


def test_review_indexes_are_backed_up_and_used_for_keyset_and_event_lookup(tmp_path):
    path = tmp_path / "review.sqlite"
    store = Store(path)
    for index in WORKFORCE_REVIEW_INDEXES:
        store.db.execute(f"DROP INDEX {index}")
    store.db.commit()
    store.db.close()
    reopened = Store(path)
    try:
        backups = list(tmp_path.glob("review.sqlite.pre-request-budget-*.bak"))
        assert len(backups) == 1
        import sqlite3
        with sqlite3.connect(backups[0]) as backup:
            assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert not set(WORKFORCE_REVIEW_INDEXES) & {r[0] for r in backup.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        def plan(sql, args):
            return " ".join(row[3] for row in reopened.db.execute("EXPLAIN QUERY PLAN " + sql, args))
        assert "idx_workforce_rejected_page" in plan(_PAGE + _OLDER + _ORDER, (100.0, "cursor", 21))
        assert "idx_events_task_history" in plan(_EVENT, ("synthetic",))
    finally:
        reopened.db.close()
