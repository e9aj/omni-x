"""Reviewed Goal allowance increases never reset usage or dispatch work."""
from concurrent.futures import ThreadPoolExecutor
import json

import pytest

from omnix.config import Settings
from omnix.goal_allowance_review import goal_allowance_request
from omnix.store import Store
from omnix.task_service import TaskService
from omnix.worker_lock import WorkerLock


@pytest.fixture
def paused_goal(tmp_path, monkeypatch):
    store = Store(tmp_path / "allowance.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store, workspace=tmp_path)
    # These tests own the durable claim and stop transitions explicitly.
    # Starting the scheduler would race those transitions with real execution.
    monkeypatch.setattr(service, "start", lambda: None)
    goal = store.create_goal("Review local work", ["Review evidence", "Summarise results"], request_limit=2, token_limit=1000)
    store.stop_goal(goal["id"], "paused")
    try:
        yield store, service, goal["id"]
    finally:
        service.close()
        store.db.close()


def request(goal_id, **overrides):
    return {"action": "preview", "goal_id": goal_id, "request_limit": 4, "token_limit": 2000,
            "reason": "More allowance is needed to review the remaining evidence.", **overrides}


def save_request(preview, **overrides):
    return {"action": "save", "goal_id": preview["goal_id"], **preview["proposed"], "reason": preview["reason"],
            "review_sha256": preview["review_sha256"], "confirmed": True, **overrides}


def test_review_saves_only_limits_and_requires_separate_resume(paused_goal):
    store, service, goal_id = paused_goal
    assert store.reserve_inference_budget(goal_id, 600)
    before = store.get_goal(goal_id)
    preview = goal_allowance_request(service, request(goal_id))
    assert store.get_goal(goal_id) == before
    with pytest.raises(ValueError):
        goal_allowance_request(service, save_request(preview, confirmed=False))
    result = goal_allowance_request(service, save_request(preview))["goal"]
    assert result["state"] == "paused" and not result["paid_authorized"]
    assert result["steps"] == before["steps"] and result["acceptance_criteria"] == before["acceptance_criteria"]
    assert result["request_budget"]["used"] == 1 and result["request_budget"]["limit_count"] == 4
    assert result["token_budget"]["reserved"] == 600 and result["token_budget"]["limit_count"] == 2000
    assert not store.jobs(10)
    assert store.db.execute("SELECT count(*) FROM events WHERE task_id=? AND kind='goal_allowance_reviewed'", (goal_id,)).fetchone()[0] == 1
    with pytest.raises(ValueError):
        goal_allowance_request(service, save_request(preview))


def test_usage_change_and_concurrent_saves_fail_closed(paused_goal):
    store, service, goal_id = paused_goal
    preview = goal_allowance_request(service, request(goal_id))
    assert store.reserve_inference_budget(goal_id, 200)
    with pytest.raises(ValueError, match="changed"):
        goal_allowance_request(service, save_request(preview))
    preview = goal_allowance_request(service, request(goal_id))

    def attempt():
        try:
            goal_allowance_request(service, save_request(preview))
            return True
        except ValueError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: attempt(), range(2))) == [False, True]
    assert store.db.execute("SELECT count(*) FROM events WHERE task_id=? AND kind='goal_allowance_reviewed'", (goal_id,)).fetchone()[0] == 1
    assert not store.jobs(10)


@pytest.mark.parametrize("overrides", [
    {"request_limit": 1}, {"request_limit": 101}, {"token_limit": 99}, {"token_limit": 10_000_001},
    {"request_limit": True}, {"reason": "too short"}, {"reason": "api_key=synthetic-value-for-testing"},
])
def test_invalid_review_never_changes_limits(paused_goal, overrides):
    store, service, goal_id = paused_goal
    before = store.get_goal(goal_id)
    with pytest.raises(ValueError):
        goal_allowance_request(service, request(goal_id, **overrides))
    assert store.get_goal(goal_id) == before


def test_paid_active_corrupt_and_other_worker_are_rejected(paused_goal):
    store, service, goal_id = paused_goal
    paid = store.create_goal("Paid goal", ["Review"], paid_authorized=True)
    store.stop_goal(paid["id"], "paused")
    with pytest.raises(ValueError, match="without paid"):
        goal_allowance_request(service, request(paid["id"]))
    draft = store.create_goal("Draft goal", ["Review"])
    with pytest.raises(ValueError, match="paused"):
        goal_allowance_request(service, request(draft["id"]))
    owner = WorkerLock(store.path)
    assert owner.acquire()
    try:
        with pytest.raises(ValueError, match="Another worker"):
            goal_allowance_request(service, request(goal_id))
    finally:
        owner.close()
    with store.db:
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps([]), goal_id))
    with pytest.raises(ValueError, match="checkpoint"):
        goal_allowance_request(service, request(goal_id))


def test_unsettled_dispatch_blocks_review_until_worker_finishes(paused_goal):
    store, service, goal_id = paused_goal
    store.set_goal_state(goal_id, "active")
    job = service._queue_goal_step(store.get_goal(goal_id))
    assert store.claim_job(job)
    store.stop_goal(goal_id, "paused")
    # Cancellation is durable before a running worker necessarily exits.
    with service._inflight_lock:
        service._inflight.add(job)
    try:
        with pytest.raises(ValueError, match="settle"):
            goal_allowance_request(service, request(goal_id))
    finally:
        with service._inflight_lock:
            service._inflight.remove(job)
    assert goal_allowance_request(service, request(goal_id))["goal_id"] == goal_id


def test_task_history_ids_are_bound_as_data(paused_goal):
    store, service, goal_id = paused_goal
    steps = store.get_goal(goal_id)["steps"]
    steps[0]["job_id"] = "' OR 1=1 --"
    with store.db:
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal_id))
    with pytest.raises(ValueError, match="history is incomplete"):
        goal_allowance_request(service, request(goal_id))
    assert not store.jobs(10)


def test_settled_task_change_invalidates_allowance_review(paused_goal):
    store, service, goal_id = paused_goal
    store.set_goal_state(goal_id, "active")
    job = service._queue_goal_step(store.get_goal(goal_id))
    assert store.claim_job(job)
    store.stop_goal(goal_id, "paused")
    preview = goal_allowance_request(service, request(goal_id))
    assert preview["settled_tasks"] == {"total": 1, "completed": 0, "failed": 0, "cancelled": 1}
    with store.db:
        store.db.execute("UPDATE jobs SET updated=updated+1 WHERE id=?", (job,))
    with pytest.raises(ValueError, match="changed"):
        goal_allowance_request(service, save_request(preview))
    assert store.get_goal(goal_id)["request_budget"]["limit_count"] == 2


def test_settled_content_change_invalidates_review_even_with_same_timestamp(paused_goal):
    store, service, goal_id = paused_goal
    store.set_goal_state(goal_id, "active")
    job = service._queue_goal_step(store.get_goal(goal_id))
    assert store.claim_job(job)
    store.stop_goal(goal_id, "paused")
    preview = goal_allowance_request(service, request(goal_id))
    with store.db:
        store.db.execute("UPDATE jobs SET error=? WHERE id=?", ("Changed local result", job))
    with pytest.raises(ValueError, match="changed"):
        goal_allowance_request(service, save_request(preview))
    assert store.get_goal(goal_id)["request_budget"]["limit_count"] == 2


def test_preview_survives_restart_only_for_unchanged_checkpoint(tmp_path):
    path = tmp_path / "restart.sqlite"
    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store, workspace=tmp_path)
    goal = store.create_goal("Review local work", ["Review evidence"], request_limit=2, token_limit=1000)
    store.stop_goal(goal["id"], "paused")
    preview = goal_allowance_request(service, request(goal["id"]))
    service.close(); store.db.close()
    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store, workspace=tmp_path)
    try:
        assert goal_allowance_request(service, save_request(preview))["goal"]["state"] == "paused"
        assert not store.jobs(10)
        with pytest.raises(ValueError):
            goal_allowance_request(service, save_request(preview))
    finally:
        service.close(); store.db.close()
