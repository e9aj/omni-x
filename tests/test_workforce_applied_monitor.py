import json

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


def test_applied_monitor_matches_only_exact_revision_and_never_changes_policy(tmp_path):
    store = Store(tmp_path / "monitor.sqlite")
    service = TaskService(Settings(), store=store)
    try:
        ident = service.save_workforce("Fixture", [{"role": "Reviewer", "prompt": "Review local evidence"}], "")
        team = lambda: next(item for item in store.workforce() if item["id"] == ident)
        source = team()
        parent = store.create_job("Private parent")

        def record(version, state, model="fixture", tokens=10):
            assignment = f"Shared task context (user supplied):\nPrivate task\n\nSpecialist assignment:\n{version['tasks'][0]['prompt']}"
            child = store.create_job(assignment, parent_job_id=parent, delegation_role="Reviewer", policy={
                "agent_id": version["tasks"][0]["agent_id"], "workforce_id": ident,
                "workforce_revision": version["revision"], "specialist_tools": [],
                "specialist_model": None, "specialist_connection_id": None, "settings_binding": {"version": 1, "provider": "fixture", "endpoint_sha256": "a" * 64}})
            assert store.claim_job(child)
            assert store.finish_job(child, state, result="Private result")
            store.record_usage(child, "local-fixture", model, tokens, 0)
            store.evaluate_task_learning(child, 2 if state == "failed" else 4, "Private feedback")
            return child

        for state in ("failed", "failed", "completed"):
            record(source, state)
        store.generate_workforce_improvement_proposals()
        proposal = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                        if item["source_revision"] == source["revision"] and item["signal"] == "repeated_failures")
        proposal_id = proposal["id"]
        if not proposal["evidence_current"]:
            store.decide_workforce_improvement_proposal(proposal_id, "refresh", proposal["evidence_sha256"])
            proposal = store.workforce_improvement_proposal(proposal_id)
        assert store.workforce_improvement_comparison(proposal_id)["outcome_review"]["applied_monitor"] is None
        store.decide_workforce_improvement_proposal(proposal_id, "approved", proposal["evidence_sha256"])
        service.update_workforce(ident, source["name"], [dict(source["tasks"][0], prompt=proposal["proposed_instruction"])],
                                 "", source["revision"], proposal_id)
        applied = team()
        for _ in range(3):
            record(applied, "completed", tokens=20)
        record(applied, "completed", model="unmatched")
        monitor = store.workforce_improvement_comparison(proposal_id)["outcome_review"]["applied_monitor"]
        assert monitor["status"] == "observational" and monitor["revision"] == applied["revision"]
        assert monitor["matched"]["status"] == "matched"
        assert monitor["matched"]["matched_per_side"] == 3
        assert monitor["matched"]["candidate_excluded"] == 1
        assert monitor["matched"]["deltas"]["provider_tokens"] == 10
        assert "Private" not in json.dumps(monitor)
        assert team()["revision"] == applied["revision"]
        restored = service.restore_workforce(ident, source["revision"], applied["revision"])
        assert restored["revision"] != applied["revision"]
        assert store.workforce_improvement_comparison(proposal_id)["outcome_review"]["applied_monitor"] == monitor
        initial = store.workforce_improvement_comparison(proposal_id)["outcome_review"]["restored_monitor"]
        assert initial["status"] == "observational" and initial["matched"]["status"] == "insufficient"
        for _ in range(3):
            record(restored, "completed", tokens=12)
        record(restored, "completed", model="different-unmatched")
        rollback = store.workforce_improvement_comparison(proposal_id)["outcome_review"]["restored_monitor"]
        assert rollback["applied_revision"] == applied["revision"] and rollback["restored_revision"] == restored["revision"]
        assert rollback["matched"]["matched_per_side"] == 3
        assert rollback["matched"]["baseline_excluded"] == 1 and rollback["matched"]["candidate_excluded"] == 1
        assert rollback["matched"]["deltas"]["provider_tokens"] == -8
        assert "Private" not in json.dumps(rollback)
        assert team()["revision"] == restored["revision"]
        with store.db:
            event = store.db.execute("SELECT id,detail FROM events WHERE task_id=? AND kind='workforce_improvement_rolled_back'", (proposal_id,)).fetchone()
            detail = json.loads(event["detail"])
            store.db.execute("UPDATE events SET detail=? WHERE id=?", (json.dumps(detail | {"restored_revision": applied["revision"]}), event["id"]))
        invalid = store.workforce_improvement_comparison(proposal_id)["outcome_review"]["restored_monitor"]
        assert invalid["status"] == "unverifiable" and invalid["matched"] is None
        with store.db:
            store.db.execute("UPDATE workforce_versions SET definition_json='{}' WHERE team_id=? AND revision=?",
                             (ident, applied["revision"]))
        broken = store.workforce_improvement_comparison(proposal_id)["outcome_review"]["applied_monitor"]
        assert broken["status"] == "unverifiable" and broken["matched"] is None
    finally:
        service.close()
        store.db.close()
