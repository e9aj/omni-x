"""Exercise durable Goal stop guards without a provider or real user data."""
import json
import threading
import time
from types import SimpleNamespace

import pytest

from omnix.config import Settings
from omnix.goal_dispatch_window import goal_dispatch_window_request
from omnix.goal_live_dispatch import require_live_goal_job
from omnix.runtime_policy import install_runtime_guards
from omnix.store import Store
from omnix.task_service import TaskService, _task_policy
from omnix.tools import ToolRegistry


def running_goal(store, window=False, policy=None):
    goal = store.create_goal("Synthetic objective", ["Review local evidence"])
    if window:
        request = {"action": "preview", "goal_id": goal["id"], "seconds": 60}
        preview = goal_dispatch_window_request(store, request)
        goal_dispatch_window_request(store, request | {"action": "save", "confirmed": True,
                                                       "review_sha256": preview["review_sha256"]})
    store.set_goal_state(goal["id"], "active")
    job = store.queue_goal_step(goal["id"], 0, {**(policy or {}), "request_budget_id": goal["id"]})
    assert store.claim_job(job)
    return goal["id"], job


@pytest.mark.parametrize("stop", ["paused", "cancelled"])
def test_durable_stop_revokes_root_and_specialist_before_monitor_observes_it(tmp_path, stop):
    path = tmp_path / "fixture.sqlite3"
    store, other = Store(path), Store(path)
    try:
        goal, root = running_goal(store)
        child = store.create_job("Synthetic specialist", parent_job_id=root, require_running_parent=True)
        assert store.claim_job(child)
        require_live_goal_job(store, root)
        require_live_goal_job(store, child)
        other.stop_goal(goal, stop)
        for job in (root, child):
            with pytest.raises(RuntimeError, match="stopped or changed"):
                require_live_goal_job(store, job)
        assert store.request_budget(goal)["used"] == 0
        assert store.token_budget(goal)["reserved"] == 0
    finally:
        other.db.close()
        store.db.close()


def test_approval_rechecks_goal_before_write(tmp_path):
    path = tmp_path / "fixture.sqlite3"
    store, other = Store(path), Store(path)
    try:
        goal, job = running_goal(store)
        settings = Settings(tool_policy="ask")
        tools = ToolRegistry(tmp_path, lambda _: (other.stop_goal(goal, "paused"), True)[1])
        runtime = SimpleNamespace(tools=tools, router=SimpleNamespace())
        def resolve():
            require_live_goal_job(store, job)
            return settings
        install_runtime_guards(runtime, settings, resolve)
        route = SimpleNamespace(provider="local", model="fixture")
        assert runtime.router.route_guard(route)
        assert "Tool error" in tools.call("write_file", {"path": "output.txt", "content": "synthetic"})
        assert not (tmp_path / "output.txt").exists()
        assert not runtime.router.route_guard(route)
        assert not tools.policy_guard()
    finally:
        other.db.close()
        store.db.close()


def test_superseded_root_and_malformed_binding_are_denied(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    try:
        goal, job = running_goal(store)
        with store.db:
            steps = json.loads(store.db.execute("SELECT steps_json FROM goals WHERE id=?", (goal,)).fetchone()[0])
            steps[0]["job_id"] = "another-job"
            store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal))
        with pytest.raises(RuntimeError, match="stopped or changed"):
            require_live_goal_job(store, job)
        with store.db:
            store.db.execute("UPDATE jobs SET policy_json=? WHERE id=?", (json.dumps({"request_budget_id": goal}), job))
        with pytest.raises(RuntimeError, match="ownership is unavailable"):
            require_live_goal_job(store, job)
        with pytest.raises(RuntimeError):
            require_live_goal_job(store, "missing")
    finally:
        store.db.close()


def test_elapsed_dispatch_window_does_not_interrupt_claimed_work(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    try:
        goal, job = running_goal(store, window=True)
        with store.db:
            steps = json.loads(store.db.execute("SELECT steps_json FROM goals WHERE id=?", (goal,)).fetchone()[0])
            steps[0]["dispatch_window"]["started_at"] = time.time() - 61
            store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal))
        require_live_goal_job(store, job)
    finally:
        store.db.close()


def test_task_runtime_rechecks_durable_goal_at_provider_boundary(tmp_path, monkeypatch):
    path = tmp_path / "fixture.sqlite3"
    store, other = Store(path), Store(path)
    settings = Settings(provider="omniroute", model="free-a", mode="FREE", free_models=["free-a"])
    service = TaskService(settings, store, tmp_path)
    try:
        goal, job = running_goal(store, policy=_task_policy(settings))
        class FixtureRuntime:
            def __init__(self, *args, **kwargs):
                self.tools, self.router = SimpleNamespace(), SimpleNamespace()

            def run(self, *args, **kwargs):
                route = SimpleNamespace(provider="omniroute", model="free-a")
                assert self.router.route_guard(route)
                other.stop_goal(goal, "paused")
                assert not self.router.route_guard(route)
                assert not self.tools.policy_guard()
                return "Synthetic result", None

        monkeypatch.setattr("omnix.task_service.AgentRuntime", FixtureRuntime)
        service._run_omnix_job(store.job(job), threading.Event(), job)
        assert store.request_budget(goal)["used"] == 0
    finally:
        service.close()
        other.db.close()
        store.db.close()


def test_non_goal_budgeted_tree_keeps_its_existing_admission_policy(tmp_path):
    store = Store(tmp_path / "fixture.sqlite3")
    try:
        root = store.create_job("Synthetic workforce", policy={"request_budget_id": "workforce-fixture"})
        child = store.create_job("Synthetic specialist", parent_job_id=root)
        # This helper adds a Goal-specific guard. Other task policies remain in force.
        require_live_goal_job(store, child)
    finally:
        store.db.close()
