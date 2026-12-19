"""Rollback attribution and follow-up use exact saved revisions only."""
import json
import time
import uuid

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


def setup_applied(tmp_path):
    store = Store(tmp_path / "rollback.sqlite")
    service = TaskService(Settings(), store=store)
    team_id = service.save_workforce("Fixture", [{"role": "Reviewer", "prompt": "Original instruction"}], "")
    original = next(team for team in store.workforce() if team["id"] == team_id)
    service.update_workforce(team_id, original["name"], [dict(original["tasks"][0], prompt="Source instruction")], "", original["revision"])
    source = next(team for team in store.workforce() if team["id"] == team_id)
    parent = store.create_job("Synthetic parent")
    def record(team, state):
        child = store.create_job("Private synthetic task", parent_job_id=parent,
            policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                    "workforce_name": team["name"], "workforce_revision": team["revision"]}, delegation_role="Reviewer")
        assert store.finish_job(child, state, result="Private synthetic result")
    for state in ("failed", "failed", "completed"):
        record(source, state)
    proposal_id = store.generate_workforce_improvement_proposals()[0]
    proposal = store.workforce_improvement_proposal(proposal_id)
    store.decide_workforce_improvement_proposal(proposal_id, "approved", proposal["evidence_sha256"])
    service.update_workforce(team_id, source["name"], [dict(source["tasks"][0], prompt=proposal["proposed_instruction"])], "", source["revision"], proposal_id)
    applied = next(team for team in store.workforce() if team["id"] == team_id)
    return store, service, original, source, applied, proposal_id, record


def test_restoring_unrelated_version_does_not_claim_proposal_rollback(tmp_path):
    store, service, original, source, applied, proposal_id, _record = setup_applied(tmp_path)
    try:
        service.restore_workforce(applied["id"], original["revision"], applied["revision"])
        assert store.workforce_improvement_proposal(proposal_id)["state"] == "applied"
        assert "rolled_back" not in [event["kind"] for event in store.workforce_improvement_history(proposal_id)["events"]]
    finally:
        service.close(); store.db.close()


def test_exact_rollback_tracks_only_restored_revision_outcomes(tmp_path):
    store, service, _original, source, applied, proposal_id, record = setup_applied(tmp_path)
    try:
        restored = service.restore_workforce(applied["id"], source["revision"], applied["revision"])
        assert restored["revision"] != source["revision"]
        for state in ("completed", "completed", "failed"):
            record(restored, state)
        with store.db:
            for index in range(110):
                store.db.execute("""INSERT INTO workforce_improvement_proposals
                    (id,workforce_id,agent_id,source_revision,agent_role,signal,proposed_instruction,evidence_json,state,created,updated)
                    VALUES (?,?,?,?,?,'retry_pressure','Review only','{}','pending',?,?)""",
                    (str(uuid.uuid4()), applied["id"], str(uuid.uuid4()), source["revision"], "Reviewer",
                     time.time() + index + 1, time.time() + index + 1))
        proposal = next(item for item in store.workforce_learning_overview()["improvement_proposals"] if item["id"] == proposal_id)
        assert proposal["state"] == "rolled_back" and proposal["restored_revision"] == restored["revision"]
        assert proposal["rollback_follow_up"]["settled_tasks"] == 3
        assert proposal["rollback_follow_up"]["failed"] == 1
        assert proposal["follow_up"] is None
        assert "Private synthetic" not in json.dumps(proposal["rollback_follow_up"])
        event = store.workforce_improvement_history(proposal_id)["events"][-1]
        assert event["restored_revision"] == restored["revision"]
        with store.db:
            store.db.execute("UPDATE workforce_versions SET definition_json='{}' WHERE team_id=? AND revision=?",
                             (applied["id"], restored["revision"]))
        assert store._exact_rollback_revision(proposal) is None
    finally:
        service.close(); store.db.close()


def test_rollback_evidence_versions_survive_normal_history_pruning(tmp_path):
    store, service, _original, source, applied, proposal_id, _record = setup_applied(tmp_path)
    try:
        current = service.restore_workforce(applied["id"], source["revision"], applied["revision"])
        restored_revision = current["revision"]
        for index in range(55):
            service.update_workforce(current["id"], current["name"],
                [dict(current["tasks"][0], prompt=f"Owner edit {index}")], "", current["revision"])
            current = next(team for team in store.workforce() if team["id"] == applied["id"])
        proposal = next(item for item in store.workforce_learning_overview()["improvement_proposals"] if item["id"] == proposal_id)
        assert proposal["restored_revision"] == restored_revision
        for revision in (source["revision"], applied["revision"], restored_revision):
            assert store.goal_workforce_version(applied["id"], revision)
    finally:
        service.close(); store.db.close()
