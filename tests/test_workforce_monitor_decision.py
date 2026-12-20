"""Owner monitoring decisions use only synthetic, local Workforce outcomes."""
import json

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService
from omnix.workforce_monitor_decision import monitor_decision, requested_rollback_review


def applied_fixture(tmp_path):
    store = Store(tmp_path / "monitor.sqlite")
    service = TaskService(Settings(), store=store)
    ident = service.save_workforce("Fixture", [{"role": "Reviewer", "prompt": "Review local evidence"}], "")
    team = lambda: next(item for item in store.workforce() if item["id"] == ident)
    source = team()
    parent = store.create_job("Private parent")

    def record(version, state, rating):
        assignment = f"Shared task context (user supplied):\nPrivate task\n\nSpecialist assignment:\n{version['tasks'][0]['prompt']}"
        child = store.create_job(assignment, parent_job_id=parent, delegation_role="Reviewer", policy={
            "agent_id": version["tasks"][0]["agent_id"], "workforce_id": ident,
            "workforce_revision": version["revision"], "specialist_tools": [],
            "specialist_model": None, "specialist_connection_id": None, "settings_binding": {"version": 1, "provider": "fixture", "endpoint_sha256": "a" * 64}})
        assert store.claim_job(child)
        assert store.finish_job(child, state, result="Private result")
        store.record_usage(child, "local-fixture", "fixture", 10, 0)
        store.evaluate_task_learning(child, rating, "Private feedback")
        return child

    for state in ("failed", "failed", "completed"):
        record(source, state, 2 if state == "failed" else 4)
    store.generate_workforce_improvement_proposals()
    proposal = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                    if item["source_revision"] == source["revision"] and item["signal"] == "repeated_failures")
    if not proposal["evidence_current"]:
        store.decide_workforce_improvement_proposal(proposal["id"], "refresh", proposal["evidence_sha256"])
        proposal = store.workforce_improvement_proposal(proposal["id"])
    store.decide_workforce_improvement_proposal(proposal["id"], "approved", proposal["evidence_sha256"])
    service.update_workforce(ident, source["name"], [dict(source["tasks"][0], prompt=proposal["proposed_instruction"])],
                             "", source["revision"], proposal["id"])
    return store, service, proposal["id"], team, record


def test_review_is_exact_local_and_preserves_history(tmp_path):
    store, service, proposal, team, record = applied_fixture(tmp_path)
    try:
        revision = team()["revision"]
        with pytest.raises(ValueError, match="matched"):
            monitor_decision(store, proposal)
        children = [record(team(), "completed", 4) for _ in range(3)]
        first = monitor_decision(store, proposal)["snapshot"]
        body = {"snapshot_sha256": first["snapshot_sha256"], "decision": "continue_observation",
                "reason": "insufficient_evidence", "confirmed": True}
        assert monitor_decision(store, proposal, body)["recorded"]
        with pytest.raises(ValueError, match="changed"):
            monitor_decision(store, proposal, body)
        current = monitor_decision(store, proposal)
        assert current["history"][0]["snapshot"] == first
        assert "Private" not in json.dumps(current)
        assert team()["revision"] == revision
        with pytest.raises(ValueError, match="already"):
            monitor_decision(store, proposal, body | {"snapshot_sha256": current["snapshot"]["snapshot_sha256"]})
        # Ratings change in opposite directions, leaving the aggregate unchanged.
        with store.db:
            store.db.execute("UPDATE task_learning SET rating=3 WHERE task_id=?", (children[0],))
            store.db.execute("UPDATE task_learning SET rating=5 WHERE task_id=?", (children[1],))
        changed = monitor_decision(store, proposal)
        assert changed["snapshot"]["matched"]["review_sha256"] != first["matched"]["review_sha256"]
        with pytest.raises(ValueError, match="changed"):
            monitor_decision(store, proposal, body | {"snapshot_sha256": current["snapshot"]["snapshot_sha256"]})
        assert monitor_decision(store, proposal, body | {"snapshot_sha256": changed["snapshot"]["snapshot_sha256"]})["recorded"]
        history = monitor_decision(store, proposal)["history"]
        assert len(history) == 2 and history[1]["snapshot"] == first
        assert team()["revision"] == revision
        with pytest.raises(ValueError, match="Invalid"):
            monitor_decision(store, proposal, body | {"confirmed": False})
        service.restore_workforce(team()["id"], first["source_revision"], revision)
        historical = monitor_decision(store, proposal)
        assert historical["snapshot"] is None and len(historical["history"]) == 2
        with pytest.raises(ValueError):
            monitor_decision(store, proposal, body)
    finally:
        service.close()
        store.db.close()


def test_monitor_history_pages_are_exclusive_and_do_not_authorise_decisions(tmp_path):
    store, service, proposal, team, record = applied_fixture(tmp_path)
    try:
        for _ in range(3):
            record(team(), "completed", 4)
        snapshot = monitor_decision(store, proposal)["snapshot"]
        body = {"snapshot_sha256": snapshot["snapshot_sha256"], "decision": "continue_observation",
                "reason": "insufficient_evidence", "confirmed": True}
        monitor_decision(store, proposal, body)
        with store.db:
            event = store.db.execute("SELECT detail FROM events WHERE task_id=? AND kind='workforce_monitor_decision'", (proposal,)).fetchone()
            for _ in range(44):
                store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,?,?,?)",
                                 (proposal, "workforce_monitor_decision", event["detail"], 1.0))
        current = monitor_decision(store, proposal)
        assert len(current["history"]) == 20 and current["older_cursor"] == current["history"][-1]["id"]
        assert current["snapshot"]["last_decision_id"] == current["history"][0]["id"]
        all_ids = [entry["id"] for entry in current["history"]]
        page = current
        while page["older_cursor"] is not None:
            cursor = page["older_cursor"]
            page = monitor_decision(store, proposal, before=cursor)
            assert page["snapshot"] is None and not page["recorded"] and not page["policy_changed"]
            assert all(entry["id"] < cursor for entry in page["history"])
            all_ids.extend(entry["id"] for entry in page["history"])
        assert len(all_ids) == 45 and len(set(all_ids)) == 45 and all_ids == sorted(all_ids, reverse=True)
        for bad in (True, 0, -1, 2**53, 999999999):
            with pytest.raises(ValueError, match="cursor"):
                monitor_decision(store, proposal, before=bad)
        with pytest.raises(ValueError, match="cursor"):
            monitor_decision(store, proposal, body, before=all_ids[0])
    finally:
        service.close()
        store.db.close()


def test_requested_rollback_requires_latest_exact_review_and_explicit_restore(tmp_path):
    store, service, proposal, team, record = applied_fixture(tmp_path)
    try:
        applied = team()["revision"]
        source = store.workforce_improvement_proposal(proposal)["source_revision"]
        children = [record(team(), "completed", 4) for _ in range(3)]
        assert requested_rollback_review(store, proposal) is None
        snapshot = monitor_decision(store, proposal)["snapshot"]
        body = {"snapshot_sha256": snapshot["snapshot_sha256"], "decision": "request_rollback_review",
                "reason": "quality_concern", "confirmed": True}
        monitor_decision(store, proposal, body)
        review = monitor_decision(store, proposal)["rollback_review"]
        assert review["source_revision"] == source and review["applied_revision"] == applied
        assert team()["revision"] == applied
        with pytest.raises(ValueError, match="changed"):
            service.restore_workforce(team()["id"], source, applied, proposal, "0" * 64, True)
        with store.db:
            store.db.execute("UPDATE task_learning SET rating=3 WHERE task_id=?", (children[0],))
        assert requested_rollback_review(store, proposal) is None
        with pytest.raises(ValueError, match="changed"):
            service.restore_workforce(team()["id"], source, applied, proposal, review["review_sha256"], True)
        fresh = monitor_decision(store, proposal)["snapshot"]
        monitor_decision(store, proposal, body | {"snapshot_sha256": fresh["snapshot_sha256"]})
        review = monitor_decision(store, proposal)["rollback_review"]
        with pytest.raises(ValueError, match="changed"):
            service.restore_workforce(team()["id"], applied, applied, proposal, review["review_sha256"], True)
        restored = service.restore_workforce(team()["id"], source, applied, proposal, review["review_sha256"], True)
        assert restored["revision"] not in {source, applied}
        assert store.workforce_improvement_proposal(proposal)["state"] == "rolled_back"
        assert requested_rollback_review(store, proposal) is None
    finally:
        service.close()
        store.db.close()


def test_later_observation_decision_revokes_requested_rollback(tmp_path):
    store, service, proposal, team, record = applied_fixture(tmp_path)
    try:
        for _ in range(3):
            record(team(), "completed", 4)
        snapshot = monitor_decision(store, proposal)["snapshot"]
        body = {"snapshot_sha256": snapshot["snapshot_sha256"], "decision": "request_rollback_review",
                "reason": "resource_concern", "confirmed": True}
        monitor_decision(store, proposal, body)
        review = monitor_decision(store, proposal)["rollback_review"]
        current = monitor_decision(store, proposal)["snapshot"]
        monitor_decision(store, proposal, body | {"snapshot_sha256": current["snapshot_sha256"],
                         "decision": "continue_observation", "reason": "acceptable_tradeoff"})
        assert requested_rollback_review(store, proposal) is None
        with pytest.raises(ValueError, match="changed"):
            service.restore_workforce(team()["id"], review["source_revision"], team()["revision"],
                                      proposal, review["review_sha256"], True)
    finally:
        service.close()
        store.db.close()
