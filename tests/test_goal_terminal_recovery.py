import json

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


@pytest.mark.parametrize("terminal", ["failed", "cancelled"])
@pytest.mark.parametrize("restart", [False, True])
def test_terminal_root_pauses_exact_goal_without_replay_or_budget_reset(tmp_path, terminal, restart):
    path = tmp_path / "terminal-goal.sqlite"
    store = Store(path)
    goal = store.create_goal("Review local fixture", ["Check local evidence"], request_limit=8, token_limit=4000)
    store.set_goal_state(goal["id"], "active")
    root = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(root)
    child = store.create_job("Synthetic owned specialist", parent_job_id=root, delegation_role="Reviewer")
    unrelated = store.create_job("Unrelated synthetic work")
    assert store.finish_running_job(root, terminal, error="private synthetic failure")
    before = store.get_goal(goal["id"])
    if restart:
        store.db.close()
        store = Store(path)
    service = TaskService(Settings(), store=store, executor=lambda *_: pytest.fail("No work should be replayed"))
    try:
        if restart:
            service._recover_goal_execution()
        else:
            # Service initialisation already cancelled the orphaned child.
            assert store.job(child)["state"] == "cancelled"
            assert store.pause_terminal_goal_after_job(root) == []
        after = store.get_goal(goal["id"])
        assert after["state"] == "paused"
        assert after["steps"][0]["job_id"] == root and after["steps"][0]["attempts"] == 1
        assert after["request_budget"] == before["request_budget"]
        assert after["token_budget"] == before["token_budget"]
        assert store.job(child)["state"] == "cancelled" and store.job(unrelated)["state"] == "queued"
        assert store.pause_terminal_goal_after_job(root) == []
        events = [event for event in store.goal_history(goal["id"]) if event["kind"] == "goal_terminal_review_required"]
        assert len(events) == 1 and "private synthetic failure" not in json.dumps(events)
        with pytest.raises(ValueError, match="owner recovery review"):
            service.goal_action(goal["id"], "resume")
        assert store.get_goal(goal["id"])["state"] == "paused"
    finally:
        service.close()
        store.db.close()


def test_unbound_or_stale_terminal_job_cannot_pause_another_cursor(tmp_path):
    store = Store(tmp_path / "unbound-goal.sqlite")
    try:
        goal = store.create_goal("Review local fixture", ["Check evidence"])
        store.set_goal_state(goal["id"], "active")
        root = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(root)
        step = store.get_goal(goal["id"])["steps"][0]
        fake = store.create_job("Unbound", policy={"goal_id": goal["id"], "goal_step_id": step["id"]})
        assert not store.claim_job(fake)
        child = store.create_job("Child", parent_job_id=root)
        assert store.pause_terminal_goal_after_job(fake) == []
        assert store.pause_terminal_goal_after_job(child) == []
        assert store.get_goal(goal["id"])["state"] == "active"
        assert store.job(root)["state"] == "running"
    finally:
        store.db.close()
