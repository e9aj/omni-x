import json
import hashlib

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService
from omnix.workforce_matched_review import matched_review_page


def test_matched_pages_bind_exact_observations_and_rollback_lineage(tmp_path):
    store = Store(tmp_path / "matched-review.sqlite")
    service = TaskService(Settings(), store=store)
    try:
        team_id = service.save_workforce("Fixture", [{"role": "Reviewer", "prompt": "Review local evidence"}], "")
        team = lambda: next(item for item in store.workforce() if item["id"] == team_id)
        source = team()
        parent = store.create_job("Private parent")

        def record(version, state, model="fixture", tokens=10):
            assignment = f"Shared task context (user supplied):\nPrivate task\n\nSpecialist assignment:\n{version['tasks'][0]['prompt']}"
            child = store.create_job(assignment, parent_job_id=parent, delegation_role="Reviewer", policy={
                "agent_id": version["tasks"][0]["agent_id"], "workforce_id": team_id,
                "workforce_revision": version["revision"], "specialist_tools": ["read_file"],
                "specialist_model": "fixture-requested", "specialist_connection_id": None, "settings_binding": {"version": 1, "provider": "fixture", "endpoint_sha256": "a" * 64}})
            assert store.claim_job(child)
            assert store.finish_job(child, state, result="Private result")
            store.record_usage(child, "local-fixture", model, tokens, 0)
            store.evaluate_task_learning(child, 2 if state == "failed" else 4, "Private feedback")
            return child

        for _ in range(12):
            record(source, "failed")
        store.generate_workforce_improvement_proposals()
        proposal = next(p for p in store.workforce_learning_overview()["improvement_proposals"]
                        if p["source_revision"] == source["revision"] and p["signal"] == "repeated_failures")
        ident = proposal["id"]
        if not proposal["evidence_current"]:
            store.decide_workforce_improvement_proposal(ident, "refresh", proposal["evidence_sha256"])
            proposal = store.workforce_improvement_proposal(ident)
        store.decide_workforce_improvement_proposal(ident, "approved", proposal["evidence_sha256"])
        service.update_workforce(team_id, source["name"], [dict(source["tasks"][0], prompt=proposal["proposed_instruction"])],
                                 "", source["revision"], ident)
        applied = team()
        for _ in range(12):
            record(applied, "completed", tokens=20)
        record(applied, "completed", model="unmatched")
        monitor = store.workforce_improvement_comparison(ident)["outcome_review"]["applied_monitor"]
        matched = monitor["matched"]
        first = matched_review_page(store, ident, "applied", 0, matched["review_sha256"])
        second = matched_review_page(store, ident, "applied", 10, matched["review_sha256"])
        assert first["pair_count"] == 12 and first["next_offset"] == 10 and second["next_offset"] is None
        assert first["coverage"] == {"left": {"unusable_metadata": 0, "no_matching_scope": 0, "surplus_in_scope": 0},
                                     "right": {"unusable_metadata": 0, "no_matching_scope": 1, "surplus_in_scope": 0}}
        assert second["coverage"] == first["coverage"]
        assert len(first["pairs"]) == 10 and len(second["pairs"]) == 2
        assert all(p["left"]["failed"] and not p["right"]["failed"] for p in first["pairs"])
        def fingerprint(value):
            return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                             separators=(",", ":")).encode()).hexdigest()
        assert all(p["scope"] == {"tools": ["read_file"], "assignment_match": "exact_saved_assignment", "route_sha256": fingerprint(["local-fixture", "fixture"]),
                                  "endpoint_scope_sha256": fingerprint(["fixture", "a" * 64]),
                                  "requested_model_sha256": fingerprint("fixture-requested")} for p in first["pairs"])
        assert "fixture-requested" not in json.dumps(first) and "local-fixture" not in json.dumps(first)
        assert first["left_revision"] == source["revision"] and first["right_revision"] == applied["revision"]
        assert "Private" not in json.dumps(first)
        with pytest.raises(ValueError, match="parameters"):
            matched_review_page(store, ident, "applied", 1, matched["review_sha256"])
        with pytest.raises(ValueError, match="changed"):
            matched_review_page(store, ident, "applied", 0, "0" * 64)
        # A changed saved gateway invalidates an already reviewed page even
        # when the provider/model labels and task outcomes are unchanged.
        changed_id = first["pairs"][0]["right"]["id"]
        with store.db:
            store.db.execute("UPDATE jobs SET policy_json=json_set(policy_json,'$.settings_binding.endpoint_sha256',?) WHERE id=?",
                             ("b" * 64, changed_id))
        with pytest.raises(ValueError, match="changed"):
            matched_review_page(store, ident, "applied", 0, matched["review_sha256"])
        with store.db:
            store.db.execute("UPDATE jobs SET policy_json=json_set(policy_json,'$.settings_binding.endpoint_sha256',?) WHERE id=?",
                             ("a" * 64, changed_id))
        restored = service.restore_workforce(team_id, source["revision"], applied["revision"])
        for _ in range(3):
            record(restored, "completed", tokens=12)
        rollback = store.workforce_improvement_comparison(ident)["outcome_review"]["restored_monitor"]
        page = matched_review_page(store, ident, "restored", 0, rollback["matched"]["review_sha256"])
        assert page["left_revision"] == applied["revision"] and page["right_revision"] == restored["revision"]
        assert page["pair_count"] == 3 and team()["revision"] == restored["revision"]
        with store.db:
            store.db.execute("UPDATE task_learning SET rating=3 WHERE task_id=?", (page["pairs"][0]["right"]["id"],))
        with pytest.raises(ValueError, match="changed"):
            matched_review_page(store, ident, "restored", 0, page["review_sha256"])
        with store.db:
            store.db.execute("UPDATE workforce_versions SET definition_json='{}' WHERE team_id=? AND revision=?",
                             (team_id, applied["revision"]))
        with pytest.raises(ValueError, match="verified"):
            matched_review_page(store, ident, "applied", 0, matched["review_sha256"])
    finally:
        service.close()
        store.db.close()
