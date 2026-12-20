import json
import uuid

import pytest

from omnix.workforce_reconsideration_inbox import reconsideration_inbox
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
