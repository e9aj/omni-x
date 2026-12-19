"""A reviewed prerequisite can precede a settled failure without erasing it."""
import hashlib

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


def insert(service, goal, ids=None):
    return service.goal_action(goal["id"], "insert_prerequisite",
        expected_current_step=goal["current_step"],
        expected_step_ids=ids or [s["id"] for s in goal["steps"]],
        before_step_id=goal["steps"][goal["current_step"]]["id"],
        revised_criterion="Verify the missing local input before continuing")


def review(service, goal_id):
    proposal = service.goal_recovery_proposal(goal_id)
    service.goal_action(goal_id, "review_recovery", step_index=proposal["step_index"],
        expected_step_id=proposal["step_id"], expected_job_id=proposal["job_id"],
        proposal_sha256=proposal["proposal_sha256"],
        owner_note="Checked the saved local task and its possible effects.")
    return proposal


def test_failed_current_prerequisite_survives_restart_and_requires_fresh_review(tmp_path):
    path = tmp_path / "prerequisite.sqlite"
    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store)
    service.start = lambda: None
    try:
        goal = store.create_goal("Review a local report", ["Produce the report", "Review the report"])
        goal_id = goal["id"]
        store.set_goal_state(goal_id, "active")
        first = service._queue_goal_step(store.get_goal(goal_id))
        assert store.claim_job(first)
        assert store.finish_running_job(first, "failed", error="synthetic missing input")
        service.goal_action(goal_id, "pause")
        old = review(service, goal_id)
        before = store.get_goal(goal_id)
        result = insert(service, before)
        assert result["task_id"] is None and not result["continued"]
        saved = result["goal"]
        target = saved["steps"][1]
        assert target["id"] == old["step_id"] and target["job_id"] == first
        assert target["attempts"] == 1 and target["depends_on"] == [saved["steps"][0]["id"]]
        assert target["deferred_recovery_reviews"][0]["proposal_sha256"] == old["proposal_sha256"]
        assert "recovery_review" not in target and len(store.jobs(20)) == 1
        assert saved["request_budget"] == before["request_budget"]
        assert saved["token_budget"] == before["token_budget"]
    finally:
        service.close(); store.db.close()

    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store)
    service.start = lambda: None
    try:
        prerequisite = service.goal_action(goal_id, "resume")["task_id"]
        assert prerequisite != first and store.claim_job(prerequisite)
        result = "The missing local input has been verified."
        assert store.finish_running_job(prerequisite, "completed", result=result)
        store.advance_goal_after_completed_job(prerequisite)
        step = store.get_goal(goal_id)["steps"][0]
        accepted = service.goal_action(goal_id, "accept_verified", "Owner checked the local input.",
            step["criterion_ids"], step_index=0, expected_step_id=step["id"], expected_job_id=prerequisite,
            result_sha256=hashlib.sha256(result.encode()).hexdigest(), result_excerpt=result)
        assert accepted["task_id"] is None and not accepted["continued"]
        assert len(store.jobs(20)) == 2
        with pytest.raises(ValueError, match="exact owner recovery review"):
            service.goal_action(goal_id, "resume")
        fresh = service.goal_recovery_proposal(goal_id)
        assert fresh["proposal_sha256"] != old["proposal_sha256"] and fresh["job_id"] == first
        with pytest.raises(ValueError, match="changed"):
            service.goal_action(goal_id, "review_recovery", step_index=fresh["step_index"],
                expected_step_id=fresh["step_id"], expected_job_id=first,
                proposal_sha256=old["proposal_sha256"], owner_note="Reviewed the exact previous local task.")
        review(service, goal_id)
        retry = service.goal_action(goal_id, "resume")["task_id"]
        target = store.get_goal(goal_id)["steps"][1]
        assert retry not in {first, prerequisite} and target["attempts"] == 2
        assert target["prior_job_ids"] == [first] and target["deferred_recovery_reviews"]
        assert store.job(first)["state"] == "failed" and len(store.jobs(20)) == 3
    finally:
        service.close(); store.db.close()


def test_insertion_rejects_stale_checkpoint_and_live_worker(tmp_path):
    store = Store(tmp_path / "guards.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    service.start = lambda: None
    try:
        goal = store.create_goal("Review local input", ["Complete local review"])
        store.set_goal_state(goal["id"], "active")
        job = service._queue_goal_step(store.get_goal(goal["id"]))
        assert store.claim_job(job)
        assert store.finish_running_job(job, "failed", error="synthetic failure")
        service.goal_action(goal["id"], "pause")
        goal = store.get_goal(goal["id"])
        with service._inflight_lock:
            service._inflight.add(job)
        try:
            with pytest.raises(ValueError, match="worker to stop"):
                insert(service, goal)
        finally:
            with service._inflight_lock:
                service._inflight.discard(job)
        with pytest.raises(ValueError, match="checkpoint changed"):
            insert(service, goal, ["00000000-0000-0000-0000-000000000000"])
        assert len(store.get_goal(goal["id"])["steps"]) == 1 and len(store.jobs(20)) == 1
    finally:
        service.close(); store.db.close()
