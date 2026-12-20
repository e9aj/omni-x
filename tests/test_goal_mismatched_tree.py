"""A failed content check must not pre-empt an already running specialist."""
import json

import pytest

from omnix.config import Settings
from omnix.goal_result_check import goal_json_check_criterion
from omnix.store import Store
from omnix.task_service import TaskService


@pytest.mark.parametrize("specialist_state,expected_review", [("completed", None), ("failed", "failed")])
def test_mismatch_waits_for_specialist_settlement(tmp_path, monkeypatch, specialist_state, expected_review):
    store = Store(tmp_path / "mismatched-tree.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store, workspace=tmp_path / "workspace")
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = store.create_goal("Review local output", [goal_json_check_criterion("/status", '"ready"'),
                                                        "Review final result"], request_limit=5, token_limit=5000)
        step = goal["steps"][0]
        store.configure_goal_json_check(goal["id"], 0, step["id"], step["criterion_ids"][0], "/status", '"ready"')
        store.set_goal_state(goal["id"], "active")
        root = service._queue_goal_step(store.get_goal(goal["id"]))
        assert store.claim_job(root)
        child = store.create_job("Synthetic specialist", parent_job_id=root, policy={"request_budget_id": goal["id"]})
        assert store.claim_job(child)
        assert store.finish_running_job(root, "completed", result='{"status":"wrong"}')
        settled_root = store.advance_goal_after_completed_job(root)
        assert service._queue_goal_cursor_if_ready(settled_root) is None
        assert store.get_goal(goal["id"])["state"] == "active"
        assert store.job(child)["state"] == "running"
        assert store.finish_running_job(child, specialist_state, result="Synthetic result" if specialist_state == "completed" else None,
                                        error="Synthetic failure" if specialist_state == "failed" else None)
        service._reconcile_goal_descendant(child)
        current = store.get_goal(goal["id"])
        assert current["state"] == "paused" and current["current_step"] == 0
        assert current["steps"][0].get("automatic_tree_review") == expected_review
        assert current["steps"][0]["job_id"] == root
        service._reconcile_goal_descendant(child)
        assert len(store.jobs()) == 2
        assert json.loads(store.job(root)["policy_json"])["goal_id"] == goal["id"]
    finally:
        service.close()
        store.db.close()
