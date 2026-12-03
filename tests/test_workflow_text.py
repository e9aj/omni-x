import json
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.config import Settings
from omnix.desktop_server import Handler
from omnix.store import Store
from omnix.task_service import TaskService
from omnix.workflow import WorkflowError, WorkflowRunner, WorkflowStep


def test_offline_text_workflow_runs_and_persists_results_without_agent(tmp_path, monkeypatch):
    store = Store(tmp_path / "workflow.sqlite")
    service = TaskService(Settings(), store=store)
    monkeypatch.setattr("omnix.task_service.AgentRuntime", lambda *_args, **_kwargs: pytest.fail("provider runtime started"))
    definition = {"nodes": [
        {"id": "input", "action": "text", "payload": {"operation": "trim", "text": "  Hello world  "}},
        {"id": "replace", "action": "text", "depends_on": ["input"], "payload": {"operation": "replace", "source_step": "input", "find": "world", "replace": "OMNI-X"}},
        {"id": "upper", "action": "text", "depends_on": ["replace"], "payload": {"operation": "uppercase", "source_step": "replace"}},
    ]}
    try:
        preview = service.preview_workflow(definition)
        assert preview["stages"] == [["input"], ["replace"], ["upper"]]
        assert preview["unavailable_actions"] == []
        assert preview["simulation"] is True
        assert preview["execution_started"] is False
        assert preview["approvals_requested"] is False
        assert preview["provider_calls_sent"] is False
        assert [step["action"] for step in preview["steps"]] == ["text", "text", "text"]
        ident = store.save_workflow("fixture", definition)
        result = service.run_workflow(ident)
        assert result["result"] == {"input": "Hello world", "replace": "Hello OMNI-X", "upper": "HELLO OMNI-X"}
        assert store.workflow_runs(ident)[0]["result"] == result["result"]
        assert store.workflows()[0]["definition"] == definition
    finally:
        service.close()
        store.db.close()


def test_text_source_requires_explicit_dependency_before_any_action():
    calls = []
    runner = WorkflowRunner(agent=lambda *_: calls.append("ran"))
    try:
        with pytest.raises(WorkflowError, match="explicit prerequisite"):
            runner.run([WorkflowStep("agent", "agent"), WorkflowStep("text", "text", {"source_step": "agent"})])
        assert calls == []
    finally:
        runner.close()


def test_text_replace_expansion_is_rejected_and_no_code_is_executed():
    runner = WorkflowRunner()
    try:
        with pytest.raises(WorkflowError, match="output exceeds"):
            runner.run([WorkflowStep("replace", "text", {"operation": "replace", "text": "a" * 10000, "find": "a", "replace": "x" * 20})])
        result = runner.run([WorkflowStep("literal", "text", {"text": "__import__('os').system('ignored')"})])
        assert result["literal"] == "__import__('os').system('ignored')"
    finally:
        runner.close()


@pytest.mark.parametrize("payload", [
    {"operation": []},
    {"operation": "replace", "text": "abc", "find": "", "replace": "x"},
    {"operation": "literal", "text": "x", "unexpected": "value"},
])
def test_invalid_text_definition_fails_during_preview(payload):
    with pytest.raises(WorkflowError):
        WorkflowRunner.plan([WorkflowStep("text", "text", payload)])


def test_authenticated_saved_text_workflow_runs_through_desktop_api(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-workflow-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("omnix.task_service.AgentRuntime", lambda *_args, **_kwargs: pytest.fail("provider runtime started"))
    store = Store()
    service = TaskService(Settings(), store=store)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = service
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    headers = {"Authorization": "Bearer synthetic-workflow-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
    definition = {"nodes": [{"id": "local", "action": "text", "payload": {"operation": "uppercase", "text": "hello"}}]}
    def request(path, body=None):
        data = None if body is None else json.dumps(body).encode()
        with urllib.request.urlopen(urllib.request.Request(base + path, data=data, headers=headers), timeout=5) as response:
            return json.load(response)
    try:
        assert request("/v1/workflows/preview", {"definition": definition})["stages"] == [["local"]]
        ident = request("/v1/workflows", {"name": "Local fixture", "definition": definition})["workflow_id"]
        run_id = request(f"/v1/workflows/{ident}/run", {})["run_id"]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            run = next(item for item in request(f"/v1/workflows/{ident}/runs")["runs"] if item["id"] == run_id)
            if run["state"] != "running":
                break
            time.sleep(0.05)
        assert run["state"] == "completed"
        assert run["result"] == {"local": "HELLO"}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        service.close()
        store.db.close()
