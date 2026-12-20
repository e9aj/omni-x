"""Owner monitoring decisions use only synthetic, local Workforce outcomes."""
import json

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService
from omnix.workforce_monitor_decision import monitor_decision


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
            "specialist_model": None, "specialist_connection_id": None})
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
