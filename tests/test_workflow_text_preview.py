import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.config import Settings
from omnix.desktop_server import Handler
from omnix.store import Store
from omnix.task_service import TaskService
from omnix.workflow import WorkflowError, WorkflowRunner, preview_text_steps


def definition():
    return {"nodes": [
        {"id": "input", "action": "text", "payload": {"operation": "literal", "text": "  Hello world  "}},
        {"id": "trim", "action": "text", "depends_on": ["input"], "payload": {"operation": "trim", "source_step": "input"}},
        {"id": "replace", "action": "text", "depends_on": ["trim"], "payload": {"operation": "replace", "source_step": "trim", "find": "world", "replace": "OMNI-X"}},
        {"id": "upper", "action": "text", "depends_on": ["replace"], "payload": {"operation": "uppercase", "source_step": "replace"}},
    ]}


def test_text_preview_matches_execution_without_callbacks_or_writes(tmp_path):
    store = Store(tmp_path / "preview.sqlite")
    service = TaskService(Settings(), store=store)
    calls = []
    service.approver = lambda *_: calls.append("approval")
    service._executor = lambda *_: calls.append("provider")
    try:
        report = service.preview_workflow_text(definition())
        assert report["simulation"] and not report["workflow_run_created"]
        assert not report["provider_calls_sent"] and not report["approvals_requested"]
        assert report["outputs"][-1]["text"] == "HELLO OMNI-X"
        assert store.workflows() == [] and store.workflow_runs() == [] and calls == []
        runner = WorkflowRunner()
        try:
            actual = runner.run(service._workflow_steps(definition()))
        finally:
            runner.close()
        assert {item["id"]: item["text"] for item in report["outputs"]} == actual
    finally:
        service.close()
        store.db.close()


def test_text_preview_rejects_mixed_invalid_and_oversized_plans(tmp_path):
    store = Store(tmp_path / "invalid.sqlite")
    service = TaskService(Settings(), store=store)
    try:
        mixed = definition()
        mixed["nodes"].append({"id": "approval", "action": "approval"})
        with pytest.raises(WorkflowError, match="text-only"):
            service.preview_workflow_text(mixed)
        invalid = definition()
        invalid["nodes"][1]["depends_on"] = []
        with pytest.raises(WorkflowError, match="source"):
            service.preview_workflow_text(invalid)
        retry = definition()
        retry["nodes"][0]["retries"] = 1
        with pytest.raises(WorkflowError, match="retries"):
            service.preview_workflow_text(retry)
        conditional = definition()
        conditional["nodes"][0]["condition"] = "user approval"
        with pytest.raises(ValueError, match="conditions"):
            service.preview_workflow_text(conditional)
        huge = {"nodes": [{"id": "a", "action": "text", "payload": {"operation": "replace", "text": "a" * 10000, "find": "a", "replace": "b" * 10000}}]}
        with pytest.raises(WorkflowError, match="output"):
            service.preview_workflow_text(huge)
        clipped = {"nodes": [{"id": "a", "action": "text", "payload": {"text": "x" * 5000}}]}
        output = service.preview_workflow_text(clipped)["outputs"][0]
        assert len(output["text"]) == 4000 and output["characters"] == 5000 and output["truncated"]
        assert store.workflow_runs() == []
    finally:
        service.close()
        store.db.close()


def test_text_preview_http_requires_authentication(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "fixture-token")
    store = Store(tmp_path / "http.sqlite")
    service = TaskService(Settings(), store=store)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = service
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/workflows/text-preview"
    data = json.dumps({"definition": definition()}).encode()
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=3)
        assert denied.value.code == 401
        headers = {"Authorization": "Bearer fixture-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=3) as response:
            assert json.load(response)["outputs"][-1]["text"] == "HELLO OMNI-X"
        assert store.workflows() == [] and store.workflow_runs() == []
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        service.close()
        store.db.close()
