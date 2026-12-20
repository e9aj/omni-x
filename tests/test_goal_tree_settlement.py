"""Goal continuation waits for the exact specialist tree and survives restart."""

import json
import threading

import pytest

from omnix.config import Settings
from omnix.goal_result_check import goal_json_check_criterion
from omnix.goal_tree_settlement import goal_for_settled_descendant, goal_tree_status
from omnix.store import Store
from omnix.task_service import TaskService


def setup_tree(store, service):
    goal = store.create_goal("Review local output", [goal_json_check_criterion("/status", '"ready"'), "Review final result"],
                             request_limit=5, token_limit=5000)
    step = goal["steps"][0]
    store.configure_goal_json_check(goal["id"], 0, step["id"], step["criterion_ids"][0], "/status", '"ready"')
    store.set_goal_state(goal["id"], "active")
    root = service._queue_goal_step(store.get_goal(goal["id"]))
    assert store.claim_job(root)
    child = store.create_job("Synthetic specialist", parent_job_id=root, policy={"request_budget_id": goal["id"]})
    return goal["id"], step["id"], root, child


@pytest.mark.parametrize("outcome", ["completed", "failed", "cancelled"])
def test_last_specialist_wakes_exact_goal_once(tmp_path, monkeypatch, outcome):
    store = Store(tmp_path / "tree.sqlite")
    entered, release = threading.Event(), threading.Event()

    def execute(_prompt, _session):
        entered.set()
        assert release.wait(5)
        if outcome == "failed":
            raise RuntimeError("synthetic failure")
        return "synthetic specialist result"

    service = TaskService(Settings(mode="FREE"), store=store, executor=execute)
    monkeypatch.setattr(service, "start", lambda: None)
    thread = None
    try:
        goal_id, step_id, root, child = setup_tree(store, service)
        thread = threading.Thread(target=service._run, args=(child,))
        thread.start()
        assert entered.wait(5)
        assert store.finish_job(root, "completed", result='{"status":"ready"}')
        settled = store.advance_goal_after_completed_job(root)
        assert service._queue_goal_cursor_if_ready(settled) is None
        assert store.get_goal(goal_id)["current_step"] == 0
        if outcome == "cancelled":
            assert service.cancel(child)
        release.set(); thread.join(5)
        assert not thread.is_alive()
        current = store.get_goal(goal_id)
        if outcome == "completed":
            assert current["current_step"] == 1 and current["steps"][0]["state"] == "accepted"
            assert len(store.jobs()) == 3
        else:
            assert current["state"] == "paused" and current["steps"][0]["automatic_tree_review"] == "failed"
            assert len(store.jobs()) == 2
        service._reconcile_goal_descendant(child)
        assert store.get_goal(goal_id)["current_step"] == current["current_step"]
        assert len(store.jobs()) == (3 if outcome == "completed" else 2)
    finally:
        release.set()
        if thread: thread.join(5)
        service.close(); store.db.close()


def test_restart_pauses_failed_tree_and_rejects_unbound_root(tmp_path, monkeypatch):
    path = tmp_path / "restart.sqlite"
    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    goal_id, step_id, root, child = setup_tree(store, service)
    assert store.finish_job(root, "completed", result='{"status":"ready"}')
    assert store.finish_job(child, "failed", error="synthetic")
    store.advance_goal_after_completed_job(root)
    service.close(); store.db.close()
    store = Store(path); service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        service._recover_goal_execution(); service._recover_goal_execution()
        assert store.get_goal(goal_id)["state"] == "paused" and len(store.jobs()) == 2
        assert goal_for_settled_descendant(store, child) is None
        with store.db:
            store.db.execute("UPDATE jobs SET policy_json=? WHERE id=?", (json.dumps({"goal_id": "other"}), root))
        assert goal_tree_status(store, goal_id, step_id, root) == "unavailable"
    finally:
        service.close(); store.db.close()


def test_oversized_tree_requires_review(tmp_path, monkeypatch):
    store = Store(tmp_path / "bounded.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal_id, step_id, root, child = setup_tree(store, service)
        assert store.finish_job(child, "completed", result="synthetic")
        for _ in range(127):
            extra = store.create_job("Synthetic", parent_job_id=root, policy={})
            assert store.finish_job(extra, "completed", result="synthetic")
        assert store.finish_job(root, "completed", result='{"status":"ready"}')
        store.advance_goal_after_completed_job(root)
        assert goal_tree_status(store, goal_id, step_id, root) == "unavailable"
        assert store.auto_verify_goal_result(goal_id)["state"] == "paused"
        assert store.get_goal(goal_id)["steps"][0]["automatic_tree_review"] == "unavailable"
    finally:
        service.close(); store.db.close()
