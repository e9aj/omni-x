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
            assert json.load(response) == {"stages": [["a"], ["b"]], "unavailable_actions": []}
        assert store.workflows() == [] and store.workflow_runs() == []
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
