"""Reviewed Goal continuation uses only local synthetic checkpoints."""
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
import json
import time

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


@pytest.fixture
def paused(tmp_path, monkeypatch):
    store = Store(tmp_path / "resume.sqlite3")
    settings = [Settings(mode="FREE")]
    service = TaskService(settings[0], store=store, workspace=tmp_path, settings_provider=lambda: settings[0])
    monkeypatch.setattr(service, "start", lambda: None)
    goal = store.create_goal("Review local evidence", ["Inspect evidence", "Summarise evidence"],
                             request_limit=3, token_limit=1000)
    store.stop_goal(goal["id"], "paused")
    try:
        yield store, service, goal["id"], settings
    finally:
        service.close()
        store.db.close()


def preview(service, goal_id):
    return service.goal_action(goal_id, "preview_resume")["review"]


def confirm(service, goal_id, review):
    return service.goal_action(goal_id, "reviewed_resume", proposal_sha256=review["review_sha256"])


def test_preview_is_read_only_and_confirmation_queues_once(paused):
    store, service, goal_id, _ = paused
    before = store.get_goal(goal_id)
    review = preview(service, goal_id)
    assert review["step_id"] == before["steps"][0]["id"]
    assert not review["paid_use_enabled"] and store.get_goal(goal_id) == before
    assert not store.jobs(10)
    with pytest.raises(ValueError):
        service.goal_action(goal_id, "reviewed_resume", proposal_sha256="bad")

    def attempt(_):
        try:
            return confirm(service, goal_id, review)["task_id"]
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, range(2)))
    assert sum(result is not None for result in results) == 1
    assert len(store.jobs(10)) == 1
    assert store.db.execute("SELECT count(*) FROM events WHERE task_id=? AND kind='goal_resume_reviewed'", (goal_id,)).fetchone()[0] == 1


def test_usage_or_policy_changes_invalidate_review(paused):
    store, service, goal_id, settings = paused
    review = preview(service, goal_id)
    assert store.reserve_inference_budget(goal_id, 100)
    with pytest.raises(ValueError, match="changed"):
        confirm(service, goal_id, review)
    review = preview(service, goal_id)
    settings[0] = replace(settings[0], tool_policy="deny" if settings[0].tool_policy != "deny" else "ask")
    with pytest.raises(ValueError, match="changed"):
        confirm(service, goal_id, review)
    assert not store.jobs(10) and store.get_goal(goal_id)["state"] == "paused"


def test_exhausted_budget_and_unpaused_goals_cannot_resume(paused):
    store, service, goal_id, _ = paused
    assert store.reserve_inference_budget(goal_id, 1000)
    with pytest.raises(ValueError, match="allowance"):
        preview(service, goal_id)
    draft = store.create_goal("Separate goal", ["Review"])
    with pytest.raises(ValueError, match="paused"):
        preview(service, draft["id"])
    assert not store.jobs(10)


def test_policy_change_between_confirmation_and_queue_rolls_back_activation(paused):
    store, service, goal_id, settings = paused
    review = preview(service, goal_id)
    original = settings[0]
    changed = replace(original, tool_policy="deny" if original.tool_policy != "deny" else "ask")
    calls = iter((original, changed))
    service.settings_provider = lambda: next(calls, changed)
    with pytest.raises(ValueError, match="policy changed"):
        confirm(service, goal_id, review)
    assert store.get_goal(goal_id)["state"] == "paused" and not store.jobs(10)
    with pytest.raises(ValueError, match="changed"):
        confirm(service, goal_id, review)
    assert store.db.execute("SELECT count(*) FROM events WHERE task_id=? AND kind='goal_resume_reviewed'", (goal_id,)).fetchone()[0] == 1


def test_changed_plan_and_expired_dispatch_window_are_not_resumed(paused):
    store, service, goal_id, _ = paused
    review = preview(service, goal_id)
    with store.db:
        store.db.execute("UPDATE goals SET objective=objective || ' revised' WHERE id=?", (goal_id,))
    with pytest.raises(ValueError, match="changed"):
        confirm(service, goal_id, review)
    steps = store.get_goal(goal_id)["steps"]
    for step in steps:
        for key in ("task_state", "result_preview", "task_error"):
            step.pop(key, None)
    steps[0]["dispatch_window"] = {"seconds": 60, "started_at": time.time() - 120}
    with store.db:
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal_id))
    with pytest.raises(ValueError, match="window"):
        preview(service, goal_id)
    assert not store.jobs(10)


def test_plan_change_during_activation_cannot_queue(paused, monkeypatch):
    store, service, goal_id, _ = paused
    review = preview(service, goal_id)
    activate = store.set_goal_state

    def change_then_activate(ident, state, **kwargs):
        with store.db:
            store.db.execute("UPDATE goals SET objective=objective || ' changed' WHERE id=?", (ident,))
        return activate(ident, state, **kwargs)

    monkeypatch.setattr(store, "set_goal_state", change_then_activate)
    with pytest.raises(ValueError, match="plan changed"):
        confirm(service, goal_id, review)
    assert store.get_goal(goal_id)["state"] == "paused" and not store.jobs(10)


def failed_review(store, service, goal_id):
    store.set_goal_state(goal_id, "active")
    job = store.queue_goal_step(goal_id, 0, {"request_budget_id": goal_id})
    assert store.finish_job(job, "failed", error="synthetic failure")
    store.stop_goal(goal_id, "paused")
    proposal = store.goal_recovery_proposal(goal_id, 0)
    store.review_goal_recovery(goal_id, 0, proposal["step_id"], job, proposal["proposal_sha256"],
                               "Checked the saved task and prior effects before a bounded retry.")
    return job, proposal


def test_prepare_failed_retry_never_dispatches_until_separate_policy_review(paused):
    store, service, goal_id, _ = paused
    job, proposal = failed_review(store, service, goal_id)
    with pytest.raises(ValueError):
        service.goal_action(goal_id, "prepare_reviewed_retry", step_index=0, proposal_sha256="a" * 64)
    result = service.goal_action(goal_id, "prepare_reviewed_retry", step_index=0,
                                 proposal_sha256=proposal["proposal_sha256"])
    step = result["goal"]["steps"][0]
    assert result["goal"]["state"] == "paused" and result["task_id"] is None and not result["continued"]
    assert step["state"] == "pending" and step["job_id"] is None and step["prior_job_ids"] == [job]
    assert len(store.jobs(10)) == 1
    with pytest.raises(ValueError):
        service.goal_action(goal_id, "prepare_reviewed_retry", step_index=0,
                            proposal_sha256=proposal["proposal_sha256"])
    resumed = confirm(service, goal_id, preview(service, goal_id))
    assert resumed["continued"] and resumed["task_id"] != job and len(store.jobs(10)) == 2


def test_changed_usage_invalidates_failed_retry_preparation(paused):
    store, service, goal_id, _ = paused
    job, proposal = failed_review(store, service, goal_id)
    assert store.reserve_inference_budget(goal_id, 100)
    with pytest.raises(ValueError, match="changed"):
        service.goal_action(goal_id, "prepare_reviewed_retry", step_index=0,
                            proposal_sha256=proposal["proposal_sha256"])
    assert store.get_goal(goal_id)["steps"][0]["job_id"] == job and len(store.jobs(10)) == 1
