import hashlib
import json
import threading
from types import SimpleNamespace

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService
from omnix.workforce_knowledge import checked_knowledge, knowledge_route, read_knowledge


@pytest.fixture
def knowledge(tmp_path, monkeypatch, service):
    root = tmp_path / "vault"
    root.mkdir()
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(root))
    data = "Synthetic reviewed reference".encode()
    (root / "reference.md").write_bytes(data)
    return root, {"version": 1, "reviewed": True, "route": knowledge_route(service.settings), "notes": [
        {"path": "reference.md", "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}]}


@pytest.fixture
def service(tmp_path):
    settings = Settings(provider="omniroute", model="fixture-free", mode="FREE", free_models=["fixture-free"])
    instance = TaskService(settings, Store(tmp_path / "workforce.sqlite3"), tmp_path)
    instance.start = lambda: None
    yield instance
    instance.close()
    instance.store.db.close()


def test_reference_validation_and_no_path_escape(knowledge):
    _, binding = knowledge
    assert read_knowledge(binding).endswith("Synthetic reviewed reference")
    for path in ("../reference.md", "/reference.md", "C:/reference.md", ".history/private.md", "a\\b.md", "a//b.md"):
        bad = {**binding, "notes": [{**binding["notes"][0], "path": path}]}
        with pytest.raises(ValueError):
            checked_knowledge(bad)
    for bad in (None, {**binding, "reviewed": False}, {**binding, "notes": binding["notes"] * 2}):
        with pytest.raises(ValueError):
            read_knowledge(bad)


def test_run_only_binding_rechecks_after_restart_and_before_provider(knowledge, service, monkeypatch):
    root, binding = knowledge
    tasks = [{"role": "Reviewer", "prompt": "Review the assignment", "allowed_tools": []}]
    parent = service.start_swarm(tasks, 2, 10000, knowledge=binding)
    policy = json.loads(service.store.job(parent)["policy_json"])
    assert policy["reviewed_workforce_knowledge"] == binding
    assert "Synthetic reviewed reference" not in json.dumps(policy)
    child = service.enqueue("Review the assignment", parent_job_id=parent, start_worker=False,
                            specialist_policy={"specialist_tools": []})
    row = service.store.job(child)
    seen = []

    class Runtime:
        def __init__(self, *args, **kwargs):
            self.router = SimpleNamespace(route_guard=None)
            self.tools = SimpleNamespace(policy_guard=None)
        def run(self, prompt, session, *, reference_context):
            seen.append(reference_context)
            assert self.router.route_guard(SimpleNamespace(provider="omniroute", model="fixture-free"))
            (root / "reference.md").write_text("Changed", encoding="utf-8")
            assert not self.router.route_guard(SimpleNamespace(provider="omniroute", model="fixture-free"))
            return "result", None

    monkeypatch.setattr("omnix.task_service.AgentRuntime", Runtime)
    # A fresh service reads only the durable reference, as after a restart.
    restarted = TaskService(service.settings, Store(service.store.path), service.workspace)
    try:
        assert restarted._run_omnix_job(row, threading.Event(), child) == ("result", None)
        assert "Synthetic reviewed reference" in seen[0]
        with pytest.raises(ValueError, match="changed"):
            restarted._run_omnix_job(row, threading.Event(), child)
        assert len(seen) == 1
    finally:
        restarted.close()
        restarted.store.db.close()
    descendant = service.enqueue("Follow-up", parent_job_id=child, start_worker=False)
    assert "reviewed_workforce_knowledge" not in json.loads(service.store.job(descendant)["policy_json"])


def test_no_implicit_read_or_external_delegation(knowledge, service, monkeypatch):
    root, binding = knowledge
    tasks = [{"role": "Reviewer", "prompt": "Review", "allowed_tools": []}]
    with pytest.raises(ValueError, match="external"):
        service.start_swarm(tasks, 1, external_allowed=True, knowledge=binding)
    with pytest.raises(ValueError, match="external"):
        service.start_swarm([{**tasks[0], "connection_id": "connection"}], 1, knowledge=binding)
    with pytest.raises(ValueError, match="model"):
        service.start_swarm([{**tasks[0], "model": "fixture-free"}], 1, knowledge=binding)
    previous_url = service.settings.base_url
    service.settings.base_url = "http://127.0.0.1:19999/v1"
    with pytest.raises(ValueError, match="provider changed"):
        service.start_swarm(tasks, 1, knowledge=binding)
    service.settings.base_url = previous_url
    (root / "reference.md").write_text("Changed", encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        service.start_swarm(tasks, 1, knowledge=binding)
    monkeypatch.setattr("omnix.workforce_knowledge.read_knowledge",
                        lambda *a, **kw: pytest.fail("Unexpected note read"))
    service.start_swarm(tasks, 1)


def test_reference_context_is_not_newly_persisted_in_conversation(knowledge, service, monkeypatch):
    from omnix.runtime import AgentRuntime
    _, binding = knowledge
    captured = []

    class Backend:
        def __init__(self, **kwargs):
            pass
        def execute(self, *, messages, **kwargs):
            captured.extend(messages)
            return "Synthetic response"

    monkeypatch.setattr("omnix.runtime.AgentExecutionBackend", Backend)
    runtime = AgentRuntime(service.settings, service.store, service.workspace, allowed_tools=[])
    result, session = runtime.run("Synthetic assignment", reference_context=read_knowledge(binding))
    assert result == "Synthetic response"
    assert "Synthetic reviewed reference" in next(m["content"] for m in captured if m["role"] == "user")
    assert "Synthetic reviewed reference" not in json.dumps(service.store.messages(session))
