import pytest

from omnix.config import Settings
from omnix.goal_dependency_add import goal_dependency_add
from omnix.goal_plan_fence import goal_dependency_edit_fence
from omnix.store import Store
from omnix.task_service import TaskService
from omnix.worker_lock import WorkerLock


@pytest.fixture
def plan(tmp_path):
    store = Store(tmp_path / "plan.sqlite")
    service = TaskService(Settings(), store=store, executor=lambda *_: pytest.fail("No execution"))
    goal = store.create_goal("Review synthetic evidence", ["Inspect", "Check", "Summarise"])
    store.set_goal_state(goal["id"], "active")
    job_id = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(job_id)
    assert store.finish_running_job(job_id, "completed", result="Synthetic result")
    store.advance_goal_after_completed_job(job_id)
    goal = store.set_goal_state(goal["id"], "paused")
    try:
        yield service, goal, job_id
    finally:
        service.close()
        store.db.close()


def test_dependency_review_waits_for_terminal_worker_to_return(plan):
    service, goal, job_id = plan
    body = {"action": "preview", "source_step_id": goal["steps"][0]["id"],
            "target_step_id": goal["steps"][2]["id"], "reason": "The summary needs the inspected evidence."}
    service._inflight.add(job_id)  # The database is terminal; the worker is still unwinding.
    with pytest.raises(ValueError, match="complete goal task tree"):
        with goal_dependency_edit_fence(service, goal["id"]):
            goal_dependency_add(service.store, goal["id"], body)
    assert not service.store.get_goal(goal["id"])["steps"][2].get("depends_on")
    service._inflight.remove(job_id)
    with goal_dependency_edit_fence(service, goal["id"]):
        review = goal_dependency_add(service.store, goal["id"], body)["review"]
    with goal_dependency_edit_fence(service, goal["id"]):
        saved = goal_dependency_add(service.store, goal["id"], body | {
            "action": "save", "review_sha256": review["review_sha256"], "confirmed": True})
    assert saved["goal"]["state"] == "paused" and saved["task_id"] is None


def test_dependency_removal_uses_same_live_fence(plan):
    service, goal, job_id = plan
    body = {"action": "preview", "source_step_id": goal["steps"][0]["id"],
            "target_step_id": goal["steps"][2]["id"], "reason": "The summary needs the inspected evidence."}
    with goal_dependency_edit_fence(service, goal["id"]):
        review = goal_dependency_add(service.store, goal["id"], body)["review"]
    with goal_dependency_edit_fence(service, goal["id"]):
        goal = goal_dependency_add(service.store, goal["id"], body | {
            "action": "save", "review_sha256": review["review_sha256"], "confirmed": True})["goal"]
    ids = [step["id"] for step in goal["steps"]]
    kwargs = dict(expected_current_step=0, expected_step_ids=ids, before_step_id=ids[2],
                  expected_dependencies=[ids[0]], dependency_id=ids[0])
    service._inflight.add(job_id)
    with pytest.raises(ValueError, match="complete goal task tree"):
        service.goal_action(goal["id"], "remove_dependency", **kwargs)
    service._inflight.remove(job_id)
    removed = service.goal_action(goal["id"], "remove_dependency", **kwargs)
    assert removed["goal"]["steps"][2]["depends_on"] == [] and not removed["continued"]


def test_other_worker_host_and_incomplete_history_fail_closed(plan):
    service, goal, job_id = plan
    other = WorkerLock(service.store.path)
    try:
        assert other.acquire()
        with pytest.raises(ValueError, match="Another worker"):
            with goal_dependency_edit_fence(service, goal["id"]):
                pytest.fail("A second host owns the queue")
    finally:
        other.close()
    with service.store._lock, service.store.db:
        service.store.db.execute("DELETE FROM jobs WHERE id=?", (job_id,))
    with pytest.raises(ValueError, match="incomplete"):
        with goal_dependency_edit_fence(service, goal["id"]):
            pytest.fail("Missing task history must not be accepted")
