"""Bounded transitive Goal evidence handoff through a persisted plan."""
import hashlib
import json

import pytest

from omnix.config import Settings
from omnix.goal_dependency_add import goal_dependency_add
from omnix.store import Store
from omnix.task_service import TaskService


def completed_chain(path):
    store = Store(path)
    goal = store.create_goal("Review a synthetic local deliverable", [f"Check synthetic item {i}" for i in range(8)],
                             request_limit=10, token_limit=5000)
    goal = store.set_goal_state(goal["id"], "paused")
    for source, target in ((0, 1), (1, 7), (2, 7)):
        body = {"action": "preview", "source_step_id": goal["steps"][source]["id"],
                "target_step_id": goal["steps"][target]["id"], "reason": "This later step requires the earlier evidence."}
        review = goal_dependency_add(store, goal["id"], body)["review"]
        goal = goal_dependency_add(store, goal["id"], body | {
            "action": "save", "review_sha256": review["review_sha256"], "confirmed": True})["goal"]
    store.set_goal_state(goal["id"], "active")
    jobs = []
    for index in range(7):
        job = store.queue_goal_step(goal["id"], index, {"request_budget_id": goal["id"]})
        jobs.append(job)
        assert store.claim_job(job)
        result = f"Synthetic result for milestone {index + 1}"
        assert store.finish_running_job(job, "completed", result=result)
        store.advance_goal_after_completed_job(job)
        step = store.get_goal(goal["id"])["steps"][index]
        store.accept_goal_step(goal["id"], index, "Owner reviewed synthetic evidence.", step["criterion_ids"],
                               expected_step_id=step["id"], expected_job_id=job,
                               result_sha256=hashlib.sha256(result.encode()).hexdigest(), result_excerpt=result)
    store.db.close()
    return goal["id"], jobs


def test_transitive_prerequisites_reach_dispatched_prompt_after_restart(tmp_path, monkeypatch):
    path = tmp_path / "goal.sqlite3"
    goal_id, jobs = completed_chain(path)
    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store, executor=lambda *_args: pytest.fail("No execution"))
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        context = store.goal_prior_evidence_context(goal_id, 7)
        entries = json.loads(context.split("\n")[-1])
        assert [entry["milestone"] for entry in entries] == [1, 2, 3, 5, 6, 7]
        assert entries[0]["transitive_prerequisite"] and not entries[0]["explicit_prerequisite"]
        assert all(entry["explicit_prerequisite"] for entry in entries[1:3])
        assert not any(entry.get("transitive_prerequisite") for entry in entries[1:])
        assert "Synthetic result for milestone 4" not in context
        assert len(context) <= 10000 and "untrusted data" in context
        with pytest.raises(ValueError, match="cannot fit"):
            store.goal_prior_evidence_context(goal_id, 7, 100)
        next_job = service._queue_goal_step(store.get_goal(goal_id))
        assert context in store.job(next_job)["prompt"]
        assert store.get_goal(goal_id)["request_budget"]["limit_count"] == 10
        assert store.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 8
    finally:
        service.close()
        store.db.close()


def test_changed_transitive_evidence_blocks_handoff_and_dispatch(tmp_path, monkeypatch):
    path = tmp_path / "goal.sqlite3"
    goal_id, jobs = completed_chain(path)
    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store, executor=lambda *_args: pytest.fail("No execution"))
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        with store.db:
            store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("Changed synthetic result", jobs[0]))
        with pytest.raises(ValueError, match="earlier owner evidence"):
            store.goal_prior_evidence_context(goal_id, 7)
        with pytest.raises(ValueError, match="earlier owner evidence"):
            service._queue_goal_step(store.get_goal(goal_id))
        assert store.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 7
    finally:
        service.close()
        store.db.close()
