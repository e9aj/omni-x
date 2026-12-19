import hashlib
import json

import pytest

from omnix.goal_dependency_add import goal_dependency_add
from omnix.store import Store
from omnix.task_service import TaskService
from omnix.config import Settings


@pytest.fixture
def store(tmp_path):
    instance = Store(tmp_path / "dependency-review.sqlite")
    yield instance
    instance.db.close()


def make_goal(store, count=5):
    return store.create_goal("Review synthetic local evidence", [f"Check local result {i + 1}" for i in range(count)],
                             request_limit=10, token_limit=5000)


def request(goal, source, target, **extra):
    return {"action": "preview", "source_step_id": goal["steps"][source]["id"],
            "target_step_id": goal["steps"][target]["id"],
            "reason": "The later review needs the earlier saved evidence.", **extra}


def test_reviewed_edge_is_bound_to_checkpoint_and_survives_restart(tmp_path):
    path = tmp_path / "edges.sqlite"
    store = Store(path)
    goal = make_goal(store)
    goal = store.set_goal_state(goal["id"], "paused")
    body = request(goal, 0, 4)
    review = goal_dependency_add(store, goal["id"], body)["review"]
    with pytest.raises(ValueError, match="fields"):
        goal_dependency_add(store, goal["id"], {**body, "action": "save", "review_sha256": review["review_sha256"], "confirmed": False})
    with pytest.raises(ValueError, match="checkpoint changed"):
        goal_dependency_add(store, goal["id"], {**body, "action": "save", "reason": "A different reason for this dependency.",
                                               "review_sha256": review["review_sha256"], "confirmed": True})
    saved = goal_dependency_add(store, goal["id"], {**body, "action": "save", "review_sha256": review["review_sha256"], "confirmed": True})
    assert saved["task_id"] is None and saved["continued"] is False
    assert saved["goal"]["state"] == "paused" and saved["goal"]["request_budget"] == goal["request_budget"]
    assert saved["goal"]["steps"][4]["depends_on"] == [goal["steps"][0]["id"]]
    with pytest.raises(ValueError, match="already exists"):
        goal_dependency_add(store, goal["id"], body)
    store.db.close()
    reopened = Store(path)
    try:
        restored = reopened.get_goal(goal["id"])
        assert restored["steps"][4]["dependency_add_reviews"][0]["review_sha256"] == review["review_sha256"]
        assert not any(s.get("job_id") for s in restored["steps"])
    finally:
        reopened.db.close()


def test_dependency_order_and_untouched_target_are_enforced(store):
    goal = make_goal(store)
    with pytest.raises(ValueError, match="Pause"):
        goal_dependency_add(store, goal["id"], request(goal, 0, 2))
    goal = store.set_goal_state(goal["id"], "paused")
    for source, target in [(3, 1), (0, 0), (2, 0)]:
        with pytest.raises(ValueError, match="precede"):
            goal_dependency_add(store, goal["id"], request(goal, source, target))
    with pytest.raises(ValueError, match="fields"):
        goal_dependency_add(store, goal["id"], request(goal, 0, 2, reason="api_key=synthetic-secret"))


def test_explicit_old_prerequisite_is_included_in_bounded_handoff(store):
    goal = make_goal(store)
    goal = store.set_goal_state(goal["id"], "paused")
    body = request(goal, 0, 4)
    review = goal_dependency_add(store, goal["id"], body)["review"]
    goal_dependency_add(store, goal["id"], {**body, "action": "save", "review_sha256": review["review_sha256"], "confirmed": True})
    store.set_goal_state(goal["id"], "active")
    for index in range(4):
        job_id = store.queue_goal_step(goal["id"], index, {"request_budget_id": goal["id"]})
        assert store.claim_job(job_id)
        result = f"Exact synthetic result for milestone {index + 1}"
        assert store.finish_running_job(job_id, "completed", result=result)
        store.advance_goal_after_completed_job(job_id)
        step = store.get_goal(goal["id"])["steps"][index]
        store.accept_goal_step(goal["id"], index, "Owner reviewed local evidence.", step["criterion_ids"],
                               expected_step_id=step["id"], expected_job_id=job_id,
                               result_sha256=hashlib.sha256(result.encode()).hexdigest(), result_excerpt=result)
    handoff = store.goal_prior_evidence_context(goal["id"], 4)
    entries = json.loads(handoff.split("\n")[-1])
    assert [e["milestone"] for e in entries] == [1, 2, 3, 4]
    assert entries[0]["explicit_prerequisite"] is True
    assert all(not e["explicit_prerequisite"] for e in entries[1:])


def test_completed_job_before_checkpoint_requires_recovery_and_owner_review(store):
    goal = make_goal(store, 1)
    store.set_goal_state(goal["id"], "active")
    job_id = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(job_id)
    result = "Exact synthetic completed result"
    assert store.finish_running_job(job_id, "completed", result=result)
    step = store.get_goal(goal["id"])["steps"][0]
    assert step["state"] == "running" and step["task_state"] == "completed"
    binding = dict(expected_step_id=step["id"], expected_job_id=job_id,
                   result_sha256=hashlib.sha256(result.encode()).hexdigest(), result_excerpt=result)
    with pytest.raises(ValueError, match="milestone must be completed"):
        store.accept_goal_step(goal["id"], 0, "Owner reviewed.", step["criterion_ids"], **binding)
    store.set_goal_state(goal["id"], "paused")
    assert store.advance_goal_after_completed_job(job_id) is None
    service = TaskService(Settings(), store=store, executor=lambda *_args: pytest.fail("No duplicate execution"))
    try:
        resumed = service.goal_action(goal["id"], "resume")
        assert not resumed["continued"] and resumed["task_id"] == job_id
        recovered = store.get_goal(goal["id"])["steps"][0]
        assert recovered["state"] == "completed" and recovered["job_id"] == job_id
        assert store.get_goal(goal["id"])["state"] != "completed"
        store.accept_goal_step(goal["id"], 0, "Owner reviewed.", step["criterion_ids"], **binding)
        assert store.get_goal(goal["id"])["state"] == "completed"
    finally:
        service.close()

def test_restart_recovers_completed_job_without_dispatch(tmp_path):
    path = tmp_path / "completion-boundary.sqlite"
    store = Store(path)
    goal = make_goal(store, 1)
    store.set_goal_state(goal["id"], "active")
    job_id = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(job_id)
    assert store.finish_running_job(job_id, "completed", result="Exact persisted fixture result")
    assert store.get_goal(goal["id"])["steps"][0]["state"] == "running"
    store.db.close()
    reopened = Store(path)
    service = TaskService(Settings(), store=reopened, executor=lambda *_args: pytest.fail("Recovery must not execute"))
    try:
        service._recover_goal_execution()
        recovered = reopened.get_goal(goal["id"])
        assert recovered["steps"][0]["state"] == "completed"
        assert recovered["steps"][0]["job_id"] == job_id
        assert recovered["state"] == "active"
        service._recover_goal_execution()
        assert reopened.get_goal(goal["id"])["steps"][0]["job_id"] == job_id
        assert reopened.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1
    finally:
        service.close()
        reopened.db.close()
