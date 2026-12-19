from types import SimpleNamespace

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


def test_workflow_uses_current_settings_and_rechecks_actions(monkeypatch, tmp_path):
    initial = Settings(provider="omniroute", model="old-free", mode="FREE", free_models=["old-free"])
    current = Settings(provider="omniroute", model="new-free", mode="FREE", free_models=["new-free"], tool_policy="ask")
    seen = []

    class FakeRuntime:
        def __init__(self, settings, *args, **kwargs):
            self.tools = SimpleNamespace()
            self.router = SimpleNamespace()
            seen.append(settings.model)

        def run(self, prompt, session):
            assert self.tools.policy_guard()
            assert self.router.route_guard(SimpleNamespace(provider="omniroute", model="new-free"))
            current.tool_policy = "deny"
            current.free_models = []
            assert not self.tools.policy_guard()
            assert not self.router.route_guard(SimpleNamespace(provider="omniroute", model="new-free"))
            return "result", None

    monkeypatch.setattr("omnix.task_service.AgentRuntime", FakeRuntime)
    store = Store(tmp_path / "workflow-policy.sqlite3")
    service = TaskService(initial, store, tmp_path, settings_provider=lambda: current)
    try:
        workflow = store.save_workflow("fixture", {"nodes": [{"id": "one", "action": "agent", "prompt": "hello"}]})
        assert service.run_workflow(workflow)["state"] == "completed"
        assert seen == ["new-free"]
    finally:
        service.close()
        store.db.close()


def test_scheduled_workflow_requires_original_definition_and_route(tmp_path):
    initial = Settings(provider="omniroute", model="free-a", mode="FREE", free_models=["free-a"])
    current = Settings(**initial.__dict__)
    store = Store(tmp_path / "scheduled-workflow-policy.sqlite3")
    service = TaskService(initial, store, tmp_path, settings_provider=lambda: current)
    service.start = lambda: None
    try:
        definition = {"nodes": [{"id": "one", "action": "agent", "prompt": "hello"}]}
        workflow = store.save_workflow("fixture", definition)
        schedule = service.schedule_workflow(workflow, "every 1h")
        policy = service._scheduled_workflow_policy(schedule, workflow)
        assert policy["settings_binding"]["model"] == "free-a"
        current.model = "free-b"
        with pytest.raises(RuntimeError, match="configuration changed"):
            service._scheduled_workflow_policy(schedule, workflow)
        current.model = "free-a"
        store.save_workflow("fixture", {"nodes": [{"id": "one", "action": "agent", "prompt": "changed"}]}, workflow)
        with pytest.raises(RuntimeError, match="Workflow changed"):
            service._scheduled_workflow_policy(schedule, workflow)
        with pytest.raises(RuntimeError, match="Workflow changed"):
            service.run_workflow(workflow, execution_policy=policy)
        assert store.workflow_runs(workflow)[0]["state"] == "failed"
    finally:
        service.close()
        store.db.close()
