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


def test_preview_is_authenticated_read_only_and_validates_graph(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "fixture-token")
    monkeypatch.setattr("omnix.desktop_server.Store", lambda *_args, **_kwargs: pytest.fail("preview must reuse the task-owned store"))
    store = Store(tmp_path / "preview.sqlite")
    service = TaskService(Settings(), store=store)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = service
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/workflows/preview"
    body = {"definition": {"nodes": [{"id": "a", "action": "agent"}, {"id": "b", "action": "approval", "depends_on": ["a"]}]}}
    data = json.dumps(body).encode()
    headers = {"Authorization": "Bearer fixture-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=3)
        assert denied.value.code == 401
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=3) as response:
            report = json.load(response)
            assert report["stages"] == [["a"], ["b"]]
            assert report["simulation"] is True
            assert report["execution_started"] is False
            assert report["approvals_requested"] is False
            assert report["provider_calls_sent"] is False
            assert [step["action"] for step in report["steps"]] == ["agent", "approval"]
            assert report["steps"][0]["required_approval"] is True
            assert report["usage"]["tokens"] == "not estimated; no provider request was sent"
        assert store.workflows() == [] and store.workflow_runs() == []
        workforce_url = f"http://127.0.0.1:{server.server_port}/v1/workforce/preview"
        workforce_body = {"name": "Fixture team", "tasks": [{"role": "Reader", "prompt": "Inspect approved notes", "allowed_tools": ["read_file"]}], "shared_context": "fixture context"}
        with pytest.raises(urllib.error.HTTPError) as workforce_denied:
            urllib.request.urlopen(urllib.request.Request(workforce_url, data=json.dumps(workforce_body).encode()), timeout=3)
        assert workforce_denied.value.code == 401
        with urllib.request.urlopen(urllib.request.Request(workforce_url, data=json.dumps(workforce_body).encode(), headers=headers), timeout=3) as response:
            workforce_report = json.load(response)
        assert workforce_report["workforce"] == "Fixture team"
        assert workforce_report["agents"][0]["tools"] == ["read_file"]
        assert workforce_report["provider_calls_sent"] is False
        assert store.workforce() == [] and store.workflow_runs() == []
        learning_url = f"http://127.0.0.1:{server.server_port}/v1/workforce/learning"
        with pytest.raises(urllib.error.HTTPError) as learning_denied:
            urllib.request.urlopen(urllib.request.Request(learning_url), timeout=3)
        assert learning_denied.value.code == 401
        with urllib.request.urlopen(urllib.request.Request(learning_url, headers=headers), timeout=3) as response:
            learning_report = json.load(response)
        assert learning_report["roles_are_agent_identities"] is False
        assert learning_report["sampled_tasks"] == 0 and learning_report["metrics"] == []
        parent = store.create_job("synthetic parent")
        child = store.create_job("private synthetic specialist prompt", parent_job_id=parent, delegation_role="Fixture reviewer")
        assert store.finish_job(child, "completed", result="private synthetic result")
        store.evaluate_task_learning(child, 5, "Strong result")
        store.record_usage(child, "fixture-provider", "fixture-model", 23, 7)
        with urllib.request.urlopen(urllib.request.Request(learning_url, headers=headers), timeout=3) as response:
            populated = json.load(response)
        reviewer = next(metric for metric in populated["metrics"] if metric["role"] == "Fixture reviewer")
        assert reviewer["completed"] == 1 and reviewer["average_user_rating"] == 5
        assert reviewer["provider_reported_tokens"] == 30 and reviewer["provider_reported_token_samples"] == 1
        assert reviewer["average_provider_reported_tokens"] == 30
        assert "private synthetic prompt" not in json.dumps(populated)
        assert "private synthetic result" not in json.dumps(populated)
        body["definition"]["nodes"][0]["depends_on"] = ["b"]
        with pytest.raises(urllib.error.HTTPError) as invalid:
            urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers), timeout=3)
        assert invalid.value.code == 400
        assert store.workflow_runs() == []
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        service.close()
        store.db.close()


def test_workforce_simulation_is_read_only_and_discloses_remote_boundary(tmp_path):
    store = Store(tmp_path / "workforce-simulation.sqlite")
    service = TaskService(Settings(), store=store)
    calls = []
    service.approver = lambda action: calls.append(("approval", action)) or True
    service._executor = lambda *_args: calls.append(("provider",)) or "should not run"
    tasks = [
        {"role": "Reader", "prompt": "Inspect local notes", "allowed_tools": ["read_file"]},
        {"role": "Remote analyst", "prompt": "Summarise the authorised brief", "model": "fixture-model", "connection_id": "11111111-1111-1111-1111-111111111111"},
    ]
    # A recorded external binding is needed; use an authorised synthetic record.
    ident = store.save_connection("Synthetic", {"kind": "agent", "protocol": "openai-compatible", "endpoint": "https://example.invalid/v1", "auth": "bearer", "billing": "unknown", "execution_policy": "external-delegation", "permissions": ["delegate"]})
    tasks[1]["connection_id"] = ident
    tasks[1]["model"] = "fixture-model"
    try:
        report = service.preview_workforce("Research", tasks, "shared synthetic context")
        assert report["simulation"] and not report["execution_started"] and not report["approvals_requested"] and not report["provider_calls_sent"]
        assert len(report["agents"]) == 2
        assert report["agents"][0]["tools"] == ["read_file"]
        assert report["agents"][1]["required_approval"] is True
        assert "cannot be guaranteed" in report["agents"][1]["external_transfer"]
        assert report["usage"]["cost"].startswith("not estimated")
        assert calls == []
        assert store.workforce() == []
        assert store.workflow_runs() == []
    finally:
        service.close()
        store.db.close()


def test_malformed_saved_workflow_marks_run_failed(tmp_path):
    store = Store(tmp_path / "malformed.sqlite")
    service = TaskService(Settings(), store=store)
    ident = store.save_workflow("fixture", {"nodes": [{"id": "broken", "depends_on": "bad"}]})
    try:
        with pytest.raises(ValueError, match="dependencies"):
            service.run_workflow(ident)
        runs = store.workflow_runs(ident)
        assert len(runs) == 1 and runs[0]["state"] == "failed"
    finally:
        service.close()
        store.db.close()


def test_external_agent_workflow_requires_zero_retries_and_explicit_prompt(tmp_path, monkeypatch):
    store = Store(tmp_path / "external.sqlite")
    service = TaskService(Settings(), store=store)
    observed = []
    def delegate(_store, ident, model, prompt, _settings, approve):
        observed.append((ident, model, prompt))
        assert approve("explicit external transfer")
        return {"answer": "synthetic", "trust": "untrusted remote output"}
    monkeypatch.setattr("omnix.external_chat_agent.delegate_chat", delegate)
    service.approver = lambda _: True
    node = {"id": "external", "action": "external_agent", "payload": {"connection_id": "fixture", "model": "agent", "prompt": "user-selected data"}}
    try:
        ident = store.save_workflow("fixture", {"nodes": [node]})
        result = service.run_workflow(ident)
        assert result["result"]["external"]["answer"] == "synthetic"
        assert observed == [("fixture", "agent", "user-selected data")]
        node["retries"] = 1
        with pytest.raises(Exception, match="policy"):
            service.preview_workflow({"nodes": [node]})
        assert len(observed) == 1
    finally:
        service.close()
        store.db.close()


def test_failed_workflow_is_not_misreported_as_user_cancelled(tmp_path, monkeypatch):
    store = Store(tmp_path / "failure.sqlite")
    service = TaskService(Settings(), store=store)
    def fail(*_args, **_kwargs):
        raise RuntimeError("synthetic failure")
    monkeypatch.setattr("omnix.external_chat_agent.delegate_chat", fail)
    ident = store.save_workflow("fixture", {"nodes": [{"id": "external", "action": "external_agent", "payload": {"connection_id": "fixture", "model": "agent", "prompt": "fixture"}}]})
    user_cancel = threading.Event()
    try:
        with pytest.raises(Exception, match="step failed"):
            service.run_workflow(ident, cancel=user_cancel)
        assert not user_cancel.is_set()
        assert store.workflow_runs(ident)[0]["state"] == "failed"
    finally:
        service.close()
        store.db.close()


def test_workflow_terminal_state_cannot_overwrite_cancellation(tmp_path):
    store = Store(tmp_path / "terminal.sqlite")
    workflow = store.save_workflow("fixture", {"nodes": [{"id": "approval", "action": "approval"}]})
    run_id = store.start_workflow_run(workflow)
    try:
        assert store.finish_workflow_run(run_id, "cancelled", error="cancelled by user")
        assert not store.finish_workflow_run(run_id, "completed", result={"unexpected": True})
        assert store.workflow_runs(workflow)[0]["state"] == "cancelled"
    finally:
        store.db.close()
