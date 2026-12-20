"""Corrected monitoring uses synthetic outcomes and preserves the approval basis."""
import concurrent.futures
import json

import pytest

from omnix.workforce_monitor_decision import monitor_decision
from omnix.workforce_restored_decision import restored_monitor_decision
from omnix.workforce_monitor_rebaseline import KIND, monitor_rebaseline, monitoring_baseline_current
from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService
from test_workforce_monitor_decision import applied_fixture


def source_rating(store, proposal):
    return store.db.execute("""SELECT l.id,l.updated,l.rating FROM task_learning l JOIN jobs j ON j.id=l.task_id
        WHERE json_extract(j.policy_json,'$.workforce_revision')=? ORDER BY l.id LIMIT 1""",
        (store.workforce_improvement_proposal(proposal)["source_revision"],)).fetchone()


def test_corrected_baseline_requires_exact_review_and_preserves_approval(tmp_path):
    store, service, ident, team, record = applied_fixture(tmp_path)
    try:
        original = store.workforce_improvement_proposal(ident)
        applied = team()["revision"]
        for _ in range(3):
            record(team(), "completed", 4)
        old_monitor = monitor_decision(store, ident)["snapshot"]
        rating = source_rating(store, ident)
        store.correct_task_learning_rating(rating["id"], 5 if rating["rating"] != 5 else 4,
                                           rating["updated"], "entry_error")
        assert not monitoring_baseline_current(store, original)
        card = next(p for p in store.workforce_learning_overview()["improvement_proposals"] if p["id"] == ident)
        assert card["comparison"]["status"] == "stale_baseline" and not card["deterioration_signal"]
        with pytest.raises(ValueError):
            monitor_decision(store, ident)
        preview = monitor_rebaseline(store, ident)["review"]
        assert preview["previous_evidence"] == original["evidence"]
        assert preview["current_evidence"]["sampled_task_ids_sha256"] == original["evidence"]["sampled_task_ids_sha256"]
        assert "Private" not in json.dumps(preview)
        assert store.db.execute("SELECT COUNT(*) FROM events WHERE task_id=? AND kind=?", (ident, KIND)).fetchone()[0] == 0
        body = {"review_sha256": preview["review_sha256"], "confirmed": True}
        with pytest.raises(ValueError):
            monitor_rebaseline(store, ident, body | {"confirmed": False})
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(monitor_rebaseline, store, ident, body) for _ in range(2)]
            outcomes = []
            for future in futures:
                try:
                    outcomes.append(future.result()["recorded"])
                except ValueError:
                    outcomes.append(False)
        assert sorted(outcomes) == [False, True]
        assert monitoring_baseline_current(store, original)
        assert store.workforce_improvement_proposal(ident)["evidence"] == original["evidence"]
        assert team()["revision"] == applied
        comparison = store.workforce_improvement_comparison(ident)["outcome_review"]
        assert comparison["monitor_rebaseline"]["current"]
        assert comparison["applied_monitor"]["status"] == "observational"
        card = next(p for p in store.workforce_learning_overview()["improvement_proposals"] if p["id"] == ident)
        assert card["comparison"]["status"] == "observational"
        snapshot = monitor_decision(store, ident)["snapshot"]
        assert snapshot and snapshot != old_monitor
        assert monitor_decision(store, ident, {"snapshot_sha256": snapshot["snapshot_sha256"],
            "decision": "request_rollback_review", "reason": "quality_concern", "confirmed": True})["recorded"]
        assert monitor_decision(store, ident)["rollback_review"] is not None
        rating = source_rating(store, ident)
        store.correct_task_learning_rating(rating["id"], 1, rating["updated"], "new_evidence")
        assert not monitoring_baseline_current(store, original)
        with pytest.raises(ValueError):
            monitor_rebaseline(store, ident, body)
        fresh = monitor_rebaseline(store, ident)["review"]
        assert fresh["previous_evidence"] == preview["current_evidence"]
        assert monitor_rebaseline(store, ident, {"review_sha256": fresh["review_sha256"], "confirmed": True})["recorded"]
    finally:
        service.close()
        store.db.close()


def test_rebaseline_rejects_changed_cohort_metrics_and_configuration(tmp_path):
    store, service, ident, team, _record = applied_fixture(tmp_path)
    try:
        original = store.workforce_improvement_proposal(ident)
        rating = source_rating(store, ident)
        store.correct_task_learning_rating(rating["id"], 5, rating["updated"], "entry_error")
        preview = monitor_rebaseline(store, ident)["review"]
        body = {"review_sha256": preview["review_sha256"], "confirmed": True}
        with store.db:
            store.db.execute("UPDATE jobs SET attempts=attempts+1 WHERE id=(SELECT task_id FROM task_learning WHERE id=?)",
                             (rating["id"],))
        with pytest.raises(ValueError, match="only|Only"):
            monitor_rebaseline(store, ident, body)
        assert not monitoring_baseline_current(store, original)
        with store.db:
            store.db.execute("UPDATE jobs SET attempts=attempts-1 WHERE id=(SELECT task_id FROM task_learning WHERE id=?)",
                             (rating["id"],))
            store.db.execute("UPDATE jobs SET policy_json=json_set(policy_json,'$.workforce_revision',?) WHERE id=(SELECT task_id FROM task_learning WHERE id=?)",
                             ("0" * 64, rating["id"]))
        with pytest.raises(ValueError, match="Only"):
            monitor_rebaseline(store, ident, body)
        with store.db:
            store.db.execute("UPDATE jobs SET policy_json=json_set(policy_json,'$.workforce_revision',?) WHERE id=(SELECT task_id FROM task_learning WHERE id=?)",
                             (original["source_revision"], rating["id"]))
        service.restore_workforce(team()["id"], original["source_revision"], team()["revision"])
        with pytest.raises(ValueError, match="changed|no longer current|applied proposal"):
            monitor_rebaseline(store, ident, body)
    finally:
        service.close()
        store.db.close()


def test_corrected_ratings_can_remove_original_signal_without_rewriting_approval(tmp_path):
    store = Store(tmp_path / "rating-signal.sqlite")
    service = TaskService(Settings(), store=store)
    try:
        team_id = service.save_workforce("Fixture", [{"role": "Reviewer", "prompt": "Review local evidence"}], "")
        team = next(t for t in store.workforce() if t["id"] == team_id)
        parent = store.create_job("Private parent")
        ratings = []
        for _ in range(3):
            child = store.create_job("Private assignment", parent_job_id=parent, delegation_role="Reviewer", policy={
                "agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id, "workforce_revision": team["revision"]})
            assert store.claim_job(child) and store.finish_job(child, "completed", result="Private result")
            ratings.append(store.evaluate_task_learning(child, 1, "Private feedback"))
        store.generate_workforce_improvement_proposals()
        proposal = next(p for p in store.workforce_learning_overview()["improvement_proposals"] if p["signal"] == "low_user_ratings")
        if not proposal["evidence_current"]:
            store.decide_workforce_improvement_proposal(proposal["id"], "refresh", proposal["evidence_sha256"])
            proposal = store.workforce_improvement_proposal(proposal["id"])
        store.decide_workforce_improvement_proposal(proposal["id"], "approved", proposal["evidence_sha256"])
        service.update_workforce(team_id, team["name"], [dict(team["tasks"][0], prompt=proposal["proposed_instruction"])],
                                 "", team["revision"], proposal["id"])
        for rating in ratings[:2]:
            store.correct_task_learning_rating(rating["id"], 5, rating["updated"], "entry_error")
        review = monitor_rebaseline(store, proposal["id"])["review"]
        assert review["signal_still_qualifies"] is False
        monitor_rebaseline(store, proposal["id"], {"review_sha256": review["review_sha256"], "confirmed": True})
        saved = store.workforce_improvement_proposal(proposal["id"])
        assert saved["evidence"]["average_user_rating"] == 1
        assert monitoring_baseline_current(store, saved)
    finally:
        service.close()
        store.db.close()


def test_rolled_back_monitor_can_review_corrected_original_cohort(tmp_path):
    store, service, ident, team, record = applied_fixture(tmp_path)
    try:
        original = store.workforce_improvement_proposal(ident)
        applied = team()["revision"]
        for _ in range(3):
            record(team(), "completed", 4)
        restored = service.restore_workforce(team()["id"], original["source_revision"], applied)["revision"]
        assert store.workforce_improvement_proposal(ident)["state"] == "rolled_back"
        for _ in range(3):
            record(team(), "completed", 4)
        rating = source_rating(store, ident)
        store.correct_task_learning_rating(rating["id"], 5, rating["updated"], "entry_error")
        assert restored_monitor_decision(store, ident)["snapshot"] is None
        review = monitor_rebaseline(store, ident)["review"]
        assert review["restored_revision"] == restored and review["applied_revision"] == applied
        body = {"review_sha256": review["review_sha256"], "confirmed": True}
        with pytest.raises(ValueError):
            monitor_rebaseline(store, ident, body | {"confirmed": False})
        assert monitor_rebaseline(store, ident, body)["recorded"]
        with pytest.raises(ValueError):
            monitor_rebaseline(store, ident, body)
        saved = store.workforce_improvement_proposal(ident)
        assert saved["evidence"] == original["evidence"] and saved["state"] == "rolled_back"
        assert team()["revision"] == restored and monitoring_baseline_current(store, saved)
        snapshot = restored_monitor_decision(store, ident)["snapshot"]
        assert snapshot and snapshot["revision"] == restored
        assert restored_monitor_decision(store, ident, {"snapshot_sha256": snapshot["snapshot_sha256"],
            "decision": "continue_observation", "reason": "monitor_more", "confirmed": True})["recorded"]
    finally:
        service.close()
        store.db.close()


def test_rollback_rebaseline_rejects_changed_restored_definition_and_cohort(tmp_path):
    store, service, ident, team, _record = applied_fixture(tmp_path)
    try:
        original = store.workforce_improvement_proposal(ident)
        restored = service.restore_workforce(team()["id"], original["source_revision"], team()["revision"])["revision"]
        rating = source_rating(store, ident)
        store.correct_task_learning_rating(rating["id"], 5, rating["updated"], "entry_error")
        review = monitor_rebaseline(store, ident)["review"]
        body = {"review_sha256": review["review_sha256"], "confirmed": True}
        with store.db:
            store.db.execute("UPDATE jobs SET attempts=attempts+1 WHERE id=(SELECT task_id FROM task_learning WHERE id=?)",
                             (rating["id"],))
        with pytest.raises(ValueError, match="Only"):
            monitor_rebaseline(store, ident, body)
        with store.db:
            store.db.execute("UPDATE jobs SET attempts=attempts-1 WHERE id=(SELECT task_id FROM task_learning WHERE id=?)",
                             (rating["id"],))
        service.restore_workforce(team()["id"], original["source_revision"], restored)
        with pytest.raises(ValueError, match="no longer current"):
            monitor_rebaseline(store, ident, body)
    finally:
        service.close()
        store.db.close()


def test_rollback_rebaseline_keeps_prior_applied_review_and_requires_exact_rollback_event(tmp_path):
    store, service, ident, team, _record = applied_fixture(tmp_path)
    try:
        original = store.workforce_improvement_proposal(ident)
        rating = source_rating(store, ident)
        store.correct_task_learning_rating(rating["id"], 5, rating["updated"], "entry_error")
        applied_review = monitor_rebaseline(store, ident)["review"]
        monitor_rebaseline(store, ident, {"review_sha256": applied_review["review_sha256"], "confirmed": True})
        restored = service.restore_workforce(team()["id"], original["source_revision"], team()["revision"])["revision"]
        rating = source_rating(store, ident)
        store.correct_task_learning_rating(rating["id"], 4, rating["updated"], "new_evidence")
        review = monitor_rebaseline(store, ident)["review"]
        assert review["previous_evidence"] == applied_review["current_evidence"]
        assert review["restored_revision"] == restored
        body = {"review_sha256": review["review_sha256"], "confirmed": True}
        with store.db:
            store.db.execute("UPDATE events SET detail='{}' WHERE task_id=? AND kind='workforce_improvement_rolled_back'", (ident,))
        with pytest.raises(ValueError, match="restored definition"):
            monitor_rebaseline(store, ident, body)
    finally:
        service.close()
        store.db.close()
