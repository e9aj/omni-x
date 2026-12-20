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
    goal = store.set_goal_state(goal["id"], "active")
    with pytest.raises(ValueError, match="Pause"):
        goal_dependency_add(store, goal["id"], request(goal, 0, 2))
    goal = store.set_goal_state(goal["id"], "paused")
    for source, target in [(3, 1), (0, 0), (2, 0)]:
        with pytest.raises(ValueError, match="precede"):
            goal_dependency_add(store, goal["id"], request(goal, source, target))
    with pytest.raises(ValueError, match="fields"):
        goal_dependency_add(store, goal["id"], request(goal, 0, 2, reason="api_key=synthetic-secret"))


def test_draft_links_are_reviewed_and_must_be_removed_before_replacing_plan(store):
    from omnix.goal_plan_fence import goal_dependency_edit_fence

    goal = make_goal(store, 3)
    service = TaskService(Settings(), store=store, executor=lambda *_args: pytest.fail("No dispatch"))
    try:
        body = request(goal, 0, 2)
        with goal_dependency_edit_fence(service, goal["id"]):
            review = goal_dependency_add(store, goal["id"], body)["review"]
        with goal_dependency_edit_fence(service, goal["id"]):
            saved = goal_dependency_add(store, goal["id"], body | {
                "action": "save", "review_sha256": review["review_sha256"], "confirmed": True})["goal"]
        assert saved["state"] == "draft" and saved["steps"][2]["depends_on"] == [goal["steps"][0]["id"]]
        assert saved["request_budget"] == goal["request_budget"] and saved["token_budget"] == goal["token_budget"]
        with pytest.raises(ValueError, match="Remove reviewed draft dependencies"):
            store.modify_goal_draft(goal["id"], "Changed objective", ["First", "Second"], "normal", 10, 5000)
        with goal_dependency_edit_fence(service, goal["id"]):
            removed = store.remove_goal_dependency(goal["id"], 0, [s["id"] for s in saved["steps"]],
                                                   saved["steps"][2]["id"], saved["steps"][2]["depends_on"],
                                                   saved["steps"][0]["id"])
        assert removed["state"] == "draft" and not removed["steps"][2]["depends_on"]
        edited = store.modify_goal_draft(goal["id"], "Changed objective", ["First", "Second"], "normal", 10, 5000)
        archived = edited["steps"][0]["prior_draft_dependency_reviews"]
        assert archived[0]["review"]["review_sha256"] == review["review_sha256"]
        assert not any(step["job_id"] for step in edited["steps"])
    finally:
        service.close()


def test_draft_link_preview_cannot_save_after_start_or_with_charged_budget(store):
    goal = make_goal(store, 3)
    body = request(goal, 0, 2)
    review = goal_dependency_add(store, goal["id"], body)["review"]
    with store.db:
        store.db.execute("UPDATE request_budgets SET used=1 WHERE id=?", (goal["id"],))
    with pytest.raises(ValueError, match="untouched draft"):
        goal_dependency_add(store, goal["id"], body | {
            "action": "save", "review_sha256": review["review_sha256"], "confirmed": True})
    store.set_goal_state(goal["id"], "active")
    with pytest.raises(ValueError, match="Pause"):
        goal_dependency_add(store, goal["id"], body)


def test_draft_links_survive_restart_and_are_used_in_evidence_handoff(tmp_path):
    path = tmp_path / "draft-links.sqlite"
    store = Store(path)
    goal = make_goal(store, 5)
    body = request(goal, 0, 4)
    review = goal_dependency_add(store, goal["id"], body)["review"]
    other = request(goal, 1, 4)
    other_review = goal_dependency_add(store, goal["id"], other)["review"]
    goal_dependency_add(store, goal["id"], body | {"action": "save", "review_sha256": review["review_sha256"], "confirmed": True})
    with pytest.raises(ValueError, match="checkpoint changed"):
        goal_dependency_add(store, goal["id"], other | {"action": "save", "review_sha256": other_review["review_sha256"], "confirmed": True})
    store.db.close()
    store = Store(path)
    try:
        restored = store.get_goal(goal["id"])
        assert restored["state"] == "draft" and restored["steps"][4]["depends_on"] == [goal["steps"][0]["id"]]
        store.set_goal_state(goal["id"], "active")
        for index in range(4):
            job_id = store.queue_goal_step(goal["id"], index, {"request_budget_id": goal["id"]})
            assert store.claim_job(job_id)
            result = f"Exact synthetic evidence for milestone {index + 1}"
            assert store.finish_running_job(job_id, "completed", result=result)
            store.advance_goal_after_completed_job(job_id)
            step = store.get_goal(goal["id"])["steps"][index]
            store.accept_goal_step(goal["id"], index, "Owner reviewed synthetic evidence.", step["criterion_ids"],
                                   expected_step_id=step["id"], expected_job_id=job_id,
                                   result_sha256=hashlib.sha256(result.encode()).hexdigest(), result_excerpt=result)
        handoff = json.loads(store.goal_prior_evidence_context(goal["id"], 4).split("\n")[-1])
        assert handoff[0]["milestone"] == 1 and handoff[0]["explicit_prerequisite"] is True
    finally:
        store.db.close()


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

def test_many_prerequisites_fit_the_real_prompt_without_losing_sources(store, monkeypatch):
    goal = make_goal(store, 10)
    goal = store.set_goal_state(goal["id"], "paused")
    for source in range(9):
        body = request(goal, source, 9)
        review = goal_dependency_add(store, goal["id"], body)["review"]
        goal_dependency_add(store, goal["id"], {**body, "action": "save",
                            "review_sha256": review["review_sha256"], "confirmed": True})
    store.set_goal_state(goal["id"], "active")
    for index in range(9):
        job_id = store.queue_goal_step(goal["id"], index, {"request_budget_id": goal["id"]})
        assert store.claim_job(job_id)
        result = ('Synthetic "quoted" \\ data ' * 30)[:500]
        assert store.finish_running_job(job_id, "completed", result=result)
        store.advance_goal_after_completed_job(job_id)
        step = store.get_goal(goal["id"])["steps"][index]
        evidence = ('Owner checked "quoted" \\ observation ' * 40)[:900]
        store.accept_goal_step(goal["id"], index, evidence, step["criterion_ids"],
                               expected_step_id=step["id"], expected_job_id=job_id,
                               result_sha256=hashlib.sha256(result.encode()).hexdigest(), result_excerpt=result)
    service = TaskService(Settings(), store=store, executor=lambda *_args: pytest.fail("No execution"))
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = store.get_goal(goal["id"])
        context = store.goal_prior_evidence_context(goal["id"], 9, 5000)
        assert len(context) <= 5000
        entries = json.loads(context.split("\n")[-1])
        assert [entry["milestone"] for entry in entries] == list(range(1, 10))
        assert all(entry["explicit_prerequisite"] and entry["excerpt_truncated"]
                   and entry["observation_truncated"] for entry in entries)
        assert all(len(entry["excerpt_sha256"]) == 64 for entry in entries)
        with pytest.raises(ValueError, match="cannot fit"):
            store.goal_prior_evidence_context(goal["id"], 9, 100)
        job_id = service._queue_goal_step(goal)
        prompt = store.job(job_id)["prompt"]
        assert len(prompt) <= 10000
        entries = json.loads(prompt.split("\n")[-1])
        assert len(entries) == 9 and all(entry["explicit_prerequisite"] for entry in entries)
    finally:
        service.close()

def test_workforce_prompt_reserves_space_for_pinned_instructions(store, monkeypatch):
    service = TaskService(Settings(), store=store, executor=lambda *_args: pytest.fail("No execution"))
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        team_id = service.save_workforce("Fixture team", [
            {"role": "Reviewer", "prompt": "Review local evidence. " * 100, "allowed_tools": []}
        ], "Synthetic context. " * 100)
        team = next(item for item in store.workforce() if item["id"] == team_id)
        goal = service.create_goal("Review local evidence", ["Check source", "Check result"],
                                   request_limit=10, token_limit=5000, workforce_id=team_id,
                                   workforce_revision=team["revision"])
        store.set_goal_state(goal["id"], "active")
        job_id = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(job_id)
        result = "Synthetic evidence " * 25
        assert store.finish_running_job(job_id, "completed", result=result)
        store.advance_goal_after_completed_job(job_id)
        step = store.get_goal(goal["id"])["steps"][0]
        store.accept_goal_step(goal["id"], 0, "Owner observation " * 50, step["criterion_ids"],
                               expected_step_id=step["id"], expected_job_id=job_id,
                               result_sha256=hashlib.sha256(result.encode()).hexdigest(), result_excerpt=result)
        next_job = service._queue_goal_step(store.get_goal(goal["id"]))
        saved = store.job(next_job)
        assignment = json.loads(saved["policy_json"])["swarm_tasks"][0]["prompt"]
        assert len(assignment) <= 10000
        assert team["tasks"][0]["prompt"] in assignment
        assert team["shared_context"].strip() in assignment
        assert "Prior owner-reviewed milestone evidence" in assignment
    finally:
        service.close()
