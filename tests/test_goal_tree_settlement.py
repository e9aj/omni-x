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


def test_reconciliation_failure_pauses_exact_bound_goal_without_retry(tmp_path, monkeypatch):
    store = Store(tmp_path / "reconciliation.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal_id, step_id, root, child = setup_tree(store, service)
        assert store.finish_job(root, "completed", result='{"status":"ready"}')
        assert store.finish_job(child, "completed", result="synthetic")
        def fail(_root):
            raise RuntimeError("private failure detail")
        monkeypatch.setattr(store, "advance_goal_after_completed_job", fail)
        service._reconcile_goal_descendant(child)
        goal = store.get_goal(goal_id)
        assert goal["state"] == "paused" and goal["current_step"] == 0
        assert goal["steps"][0]["id"] == step_id and goal["steps"][0]["job_id"] == root
        assert store.job(root)["state"] == store.job(child)["state"] == "completed"
        assert len(store.jobs()) == 2
        history = store.goal_history(goal_id)
        assert any(e["kind"] == "goal_continuation_blocked" for e in history)
        assert all("private failure detail" not in e["detail"] for e in history)
        service._reconcile_goal_descendant(child)
        assert len(store.jobs()) == 2
    finally:
        service.close(); store.db.close()


def test_reconciliation_pause_does_not_change_an_advanced_goal(tmp_path, monkeypatch):
    from omnix.goal_tree_settlement import pause_failed_goal_reconciliation
    store = Store(tmp_path / "advanced.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal_id, _, root, child = setup_tree(store, service)
        assert store.finish_job(root, "completed", result='{"status":"ready"}')
        assert store.finish_job(child, "completed", result="synthetic")
        goal = store.advance_goal_after_completed_job(root)
        service._queue_goal_cursor_if_ready(goal)
        assert not pause_failed_goal_reconciliation(store, goal_id, root)
        assert store.get_goal(goal_id)["state"] == "active"
    finally:
        service.close(); store.db.close()


def test_reconciliation_failure_does_not_pause_a_concurrently_advanced_cursor(tmp_path, monkeypatch):
    store = Store(tmp_path / "race.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal_id, _, root, child = setup_tree(store, service)
        assert store.finish_job(root, "completed", result='{"status":"ready"}')
        assert store.finish_job(child, "completed", result="synthetic")
        advance = store.advance_goal_after_completed_job
        def advance_then_fail(job_id):
            goal = advance(job_id)
            store.auto_verify_goal_result(goal["id"])
            raise RuntimeError("synthetic concurrent failure")
        monkeypatch.setattr(store, "advance_goal_after_completed_job", advance_then_fail)
        service._reconcile_goal_descendant(child)
        goal = store.get_goal(goal_id)
        assert goal["state"] == "active" and goal["current_step"] == 1
        assert goal["steps"][1]["state"] == "pending" and not goal["steps"][1].get("job_id")
        assert len(store.jobs()) == 2
    finally:
        service.close(); store.db.close()


@pytest.mark.parametrize("queued_elsewhere", [False, True])
def test_queue_failure_after_verified_successor_pauses_only_if_still_unbound(tmp_path, monkeypatch, queued_elsewhere):
    store = Store(tmp_path / "successor.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal_id, _, root, child = setup_tree(store, service)
        assert store.finish_job(root, "completed", result='{"status":"ready"}')
        assert store.finish_job(child, "completed", result="synthetic")
        completed = store.advance_goal_after_completed_job(root)
        queue = service._queue_goal_step
        def fail(goal):
            if queued_elsewhere:
                queue(goal)
            raise RuntimeError("synthetic queue failure")
        monkeypatch.setattr(service, "_queue_goal_step", fail)
        with pytest.raises(RuntimeError):
            service._queue_goal_cursor_if_ready(completed)
        goal = store.get_goal(goal_id)
        assert goal["current_step"] == 1 and goal["steps"][0]["state"] == "accepted"
        assert goal["state"] == ("active" if queued_elsewhere else "paused")
        assert len(store.jobs()) == (3 if queued_elsewhere else 2)
    finally:
        service.close(); store.db.close()


@pytest.mark.parametrize("advanced", [False, True])
def test_restart_recovery_failure_pauses_only_snapshot_bound_goal(tmp_path, monkeypatch, advanced):
    store = Store(tmp_path / "restart-failure.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal_id, _, root, child = setup_tree(store, service)
        assert store.finish_job(root, "completed", result='{"status":"ready"}')
        assert store.finish_job(child, "completed", result="synthetic")
        store.advance_goal_after_completed_job(root)
        def fail_recovery(_goal):
            if advanced:
                store.auto_verify_goal_result(goal_id)
            raise RuntimeError("private synthetic failure")
        monkeypatch.setattr(service, "_recover_one_goal", fail_recovery)
        service._recover_goal_execution()
        current = store.get_goal(goal_id)
        assert current["state"] == ("active" if advanced else "paused")
        assert current["current_step"] == (1 if advanced else 0)
        assert len(store.jobs()) == 2
        assert all("private synthetic failure" not in e["detail"] for e in store.goal_history(goal_id))
    finally:
        service.close(); store.db.close()


@pytest.mark.parametrize("root_state", ["completed", "failed", "running"])
def test_restart_failure_handles_nonautomatic_bound_roots(tmp_path, monkeypatch, root_state):
    store = Store(tmp_path / "manual-restart.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal_id, _, root, child = setup_tree(store, service)
        goal = store.get_goal(goal_id)
        steps = goal["steps"]
        steps[0].pop("automatic_json_check", None)
        with store.db:
            store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal_id))
        if root_state != "running":
            assert store.finish_job(root, root_state, result="synthetic" if root_state == "completed" else None,
                                    error="synthetic" if root_state == "failed" else None)
        if root_state == "completed":
            assert store.finish_job(child, "completed", result="synthetic")
            store.advance_goal_after_completed_job(root)
        def fail(_goal):
            raise RuntimeError("private synthetic failure")
        monkeypatch.setattr(service, "_recover_one_goal", fail)
        service._recover_goal_execution()
        current = store.get_goal(goal_id)
        assert current["state"] == ("active" if root_state == "running" else "paused")
        assert store.job(root)["state"] == root_state
        if root_state == "failed":
            assert store.job(child)["state"] == "cancelled"
        assert len(store.jobs()) == 2
    finally:
        service.close(); store.db.close()
