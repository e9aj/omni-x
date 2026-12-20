from concurrent.futures import ThreadPoolExecutor
import json
import time
from types import SimpleNamespace

import pytest

from omnix.config import Settings
from omnix.goal_dispatch_window import goal_dispatch_window_request
from omnix.goal_window_renewal import goal_window_renewal_request
from omnix.store import Store
from omnix.task_service import TaskService
from omnix.worker_lock import WorkerLock


@pytest.fixture
def expired_goal(tmp_path):
    store = Store(tmp_path / "renewal.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store, workspace=tmp_path)
    goal = store.create_goal("Review local evidence", ["Inspect evidence", "Summarise evidence"],
                             request_limit=5, token_limit=5000)
    body = {"action": "preview", "goal_id": goal["id"], "seconds": 60}
    review = goal_dispatch_window_request(store, body)
    goal_dispatch_window_request(store, body | {"action": "save", "confirmed": True,
                                                "review_sha256": review["review_sha256"]})
    store.set_goal_state(goal["id"], "active")
    job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(job)
    assert store.finish_job(job, "completed", result="Synthetic reviewed result")
    store.advance_goal_after_completed_job(job)
    store.stop_goal(goal["id"], "paused")
    steps = store.get_goal(goal["id"])["steps"]
    steps[0]["dispatch_window"]["started_at"] = time.time() - 61
    with store.db:
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
    try:
        yield store, service, goal["id"], job
    finally:
        service.close()
        store.db.close()


def request(goal_id, **overrides):
    return {"action": "preview", "goal_id": goal_id, "seconds": 120,
            "reason": "Allow time to review the remaining local milestone.", **overrides}


def save(review, **overrides):
    return request(review["goal_id"], action="save", seconds=review["seconds"], reason=review["reason"],
                   review_sha256=review["review_sha256"], confirmed=True, **overrides)


def test_renewal_preserves_history_budget_and_requires_separate_resume(expired_goal):
    store, service, goal_id, job = expired_goal
    before = store.get_goal(goal_id)
    with pytest.raises(ValueError, match="window"):
        store.set_goal_state(goal_id, "active")
    review = goal_window_renewal_request(service, request(goal_id))
    assert store.get_goal(goal_id) == before
    result = goal_window_renewal_request(service, save(review))["goal"]
    assert result["state"] == "paused" and not result["paid_authorized"]
    assert result["request_budget"] == before["request_budget"]
    assert result["token_budget"] == before["token_budget"]
    assert result["steps"][0]["job_id"] == job
    assert result["steps"][0]["state"] == before["steps"][0]["state"]
    assert result["steps"][0]["dispatch_window_history"][0]["started_at"] == before["steps"][0]["dispatch_window"]["started_at"]
    assert len(store.jobs(10)) == 1
    with pytest.raises(ValueError):
        goal_window_renewal_request(service, save(review))
    assert store.set_goal_state(goal_id, "active")["state"] == "active"
    assert len(store.jobs(10)) == 1


def test_stale_result_usage_and_concurrent_confirmation(expired_goal):
    store, service, goal_id, job = expired_goal
    review = goal_window_renewal_request(service, request(goal_id))
    with store.db:
        store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("Changed synthetic result", job))
    with pytest.raises(ValueError, match="changed"):
        goal_window_renewal_request(service, save(review))
    review = goal_window_renewal_request(service, request(goal_id))
    assert store.reserve_inference_budget(goal_id, 100)
    with pytest.raises(ValueError, match="changed"):
        goal_window_renewal_request(service, save(review))
    review = goal_window_renewal_request(service, request(goal_id))
    def attempt(_):
        try:
            goal_window_renewal_request(service, save(review))
            return True
        except ValueError:
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, range(2))) == [False, True]
    assert len(store.jobs(10)) == 1


@pytest.mark.parametrize("changes", [{"seconds": True}, {"seconds": 59}, {"seconds": 86401},
                                     {"reason": "too short"}, {"reason": "api_key=synthetic-value-for-testing"}])
def test_invalid_requests_do_not_change_goal(expired_goal, changes):
    store, service, goal_id, _ = expired_goal
    before = store.get_goal(goal_id)
    with pytest.raises(ValueError):
        goal_window_renewal_request(service, request(goal_id, **changes))
    assert store.get_goal(goal_id) == before


def test_live_worker_and_paid_goal_are_blocked(expired_goal):
    store, service, goal_id, job = expired_goal
    with service._inflight_lock:
        service._inflight.add(job)
    try:
        with pytest.raises(ValueError, match="settle"):
            goal_window_renewal_request(service, request(goal_id))
    finally:
        with service._inflight_lock:
            service._inflight.remove(job)
    owner = WorkerLock(store.path)
    assert owner.acquire()
    try:
        with pytest.raises(ValueError, match="Another worker"):
            goal_window_renewal_request(service, request(goal_id))
    finally:
        owner.close()
    with store.db:
        store.db.execute("UPDATE goals SET paid_authorized=1 WHERE id=?", (goal_id,))
    with pytest.raises(ValueError, match="without paid"):
        goal_window_renewal_request(service, request(goal_id))


def test_renewal_history_is_bounded_and_new_window_cannot_be_extended_early(expired_goal, monkeypatch):
    import omnix.goal_window_renewal as renewal

    store, service, goal_id, _ = expired_goal
    clock = [time.time()]
    monkeypatch.setattr(renewal, "time", SimpleNamespace(time=lambda: clock[0]))
    for count in range(renewal.MAX_RENEWALS):
        review = goal_window_renewal_request(service, request(goal_id))
        goal = goal_window_renewal_request(service, save(review))["goal"]
        assert len(goal["steps"][0]["dispatch_window_history"]) == count + 1
        with pytest.raises(ValueError, match="expired|history"):
            goal_window_renewal_request(service, request(goal_id))
        clock[0] += 121
    with pytest.raises(ValueError, match="renewal limit"):
        goal_window_renewal_request(service, request(goal_id))
    assert store.get_goal(goal_id)["state"] == "paused"
    assert len(store.jobs(10)) == 1


def test_unlimited_and_active_goals_cannot_renew(tmp_path):
    store = Store(tmp_path / "unlimited.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store, workspace=tmp_path)
    try:
        goal = store.create_goal("Local objective", ["Review outcome"])
        store.stop_goal(goal["id"], "paused")
        with pytest.raises(ValueError, match="expired"):
            goal_window_renewal_request(service, request(goal["id"]))
        store.set_goal_state(goal["id"], "active")
        with pytest.raises(ValueError, match="Pause"):
            goal_window_renewal_request(service, request(goal["id"]))
    finally:
        service.close(); store.db.close()
