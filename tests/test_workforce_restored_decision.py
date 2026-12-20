"""Post-rollback decisions use synthetic exact-revision observations only."""
import json

import pytest

from omnix.workforce_restored_decision import KIND, restored_monitor_decision
from test_workforce_monitor_decision import applied_fixture


def restored_fixture(tmp_path):
    store, service, proposal, team, record = applied_fixture(tmp_path)
    applied = team()
    for _ in range(3):
        record(applied, "completed", 4)
    source = store.workforce_improvement_proposal(proposal)["source_revision"]
    restored = service.restore_workforce(applied["id"], source, applied["revision"])
    for _ in range(3):
        record(restored, "completed", 4)
    return store, service, proposal, team, record, applied, restored


def test_restored_disposition_is_exact_and_does_not_change_team(tmp_path):
    store, service, proposal, team, record, applied, restored = restored_fixture(tmp_path)
    try:
        review = restored_monitor_decision(store, proposal)
        snapshot = review["snapshot"]
        assert snapshot["source_revision"] == applied["revision"]
        assert snapshot["revision"] == restored["revision"]
        assert snapshot["matched"]["matched_per_side"] == 3
        assert "Private" not in json.dumps(review)
        body = {"snapshot_sha256": snapshot["snapshot_sha256"], "decision": "close_followup",
                "reason": "acceptable_outcome", "confirmed": True}
        with pytest.raises(ValueError):
            restored_monitor_decision(store, proposal, body | {"confirmed": False})
        assert restored_monitor_decision(store, proposal, body)["recorded"]
        assert team()["revision"] == restored["revision"]
        with pytest.raises(ValueError, match="changed"):
            restored_monitor_decision(store, proposal, body)
        refreshed = restored_monitor_decision(store, proposal)
        with pytest.raises(ValueError, match="already"):
            restored_monitor_decision(store, proposal, body | {"snapshot_sha256": refreshed["snapshot"]["snapshot_sha256"]})
        with store.db:
            store.db.execute("UPDATE task_learning SET rating=3 WHERE task_id IN "
                             "(SELECT id FROM jobs WHERE json_extract(policy_json,'$.workforce_revision')=?)",
                             (restored["revision"],))
        with pytest.raises(ValueError, match="changed"):
            restored_monitor_decision(store, proposal, body | {"snapshot_sha256": refreshed["snapshot"]["snapshot_sha256"]})
        changed = restored_monitor_decision(store, proposal)
        assert changed["snapshot"]["matched"]["review_sha256"] != snapshot["matched"]["review_sha256"]
        assert changed["history"][0]["snapshot"] == snapshot
        service.update_workforce(restored["id"], restored["name"], [dict(restored["tasks"][0], prompt="Edited locally")],
                                 "", restored["revision"])
        historical = restored_monitor_decision(store, proposal)
        assert historical["snapshot"] is None and len(historical["history"]) == 1
        with pytest.raises(ValueError, match="changed"):
            restored_monitor_decision(store, proposal, body | {"snapshot_sha256": changed["snapshot"]["snapshot_sha256"]})
    finally:
        service.close()
        store.db.close()


def test_history_paging_and_unverified_lineage_fail_closed(tmp_path):
    store, service, proposal, team, record, applied, restored = restored_fixture(tmp_path)
    try:
        snap = restored_monitor_decision(store, proposal)["snapshot"]
        restored_monitor_decision(store, proposal, {"snapshot_sha256": snap["snapshot_sha256"],
            "decision": "continue_observation", "reason": "monitor_more", "confirmed": True})
        with store.db:
            row = store.db.execute("SELECT detail FROM events WHERE task_id=? AND kind=?", (proposal, KIND)).fetchone()
            for _ in range(21):
                store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,?,?,?)",
                                 (proposal, KIND, row["detail"], 1.0))
        first = restored_monitor_decision(store, proposal)
        assert len(first["history"]) == 20 and first["older_cursor"]
        older = restored_monitor_decision(store, proposal, before=first["older_cursor"])
        assert len(older["history"]) == 2 and older["snapshot"] is None and not older["recorded"]
        assert max(e["id"] for e in older["history"]) < first["older_cursor"]
        for cursor in (True, 0, 2**53, 99999999):
            with pytest.raises(ValueError):
                restored_monitor_decision(store, proposal, before=cursor)
        with store.db:
            store.db.execute("UPDATE events SET detail='{}' WHERE task_id=? AND kind='workforce_improvement_rolled_back'", (proposal,))
        assert restored_monitor_decision(store, proposal)["snapshot"] is None
        with store.db:
            store.db.execute("UPDATE events SET detail='{}' WHERE task_id=? AND kind=?", (proposal, KIND))
        with pytest.raises(ValueError, match="history"):
            restored_monitor_decision(store, proposal)
    finally:
        service.close()
        store.db.close()
