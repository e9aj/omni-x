import json
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.config import Settings
from omnix.desktop_server import Handler
from omnix.store import Store
from omnix.task_service import TaskService
from omnix.runtime import AgentRuntime


def test_workforce_migration_preserves_legacy_backup(tmp_path):
    path = tmp_path / 'legacy.sqlite'
    db = sqlite3.connect(path)
    db.execute('CREATE TABLE legacy (value TEXT)')
    db.execute("INSERT INTO legacy VALUES ('preserved')")
    db.execute('CREATE TABLE request_budgets (id TEXT)')
    db.execute('CREATE TABLE token_budgets (id TEXT)')
    db.commit()
    db.close()
    store = Store(path)
    store.db.close()
    backups = list(tmp_path.glob('legacy.sqlite.pre-request-budget-*.bak'))
    assert len(backups) == 1
    backup = sqlite3.connect(backups[0])
    try:
        assert backup.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert backup.execute('SELECT value FROM legacy').fetchone()[0] == 'preserved'
        assert backup.execute("SELECT 1 FROM sqlite_master WHERE name='workforce'").fetchone() is None
    finally:
        backup.close()


def test_workforce_persists_and_validates(tmp_path):
    path = tmp_path / 'state.sqlite'
    store = Store(path)
    service = TaskService(Settings(), store=store)
    try:
        ident = service.save_workforce('Review team', [{'role': 'reviewer', 'prompt': 'Review changes'}], 'Use local context')
        assert store.workforce()[0] == {'id': ident, 'name': 'Review team', 'tasks': [{'role': 'reviewer', 'prompt': 'Review changes'}], 'shared_context': 'Use local context'}
        with pytest.raises(ValueError):
            service.save_workforce('Invalid', [{'role': 'reviewer', 'prompt': 'x', 'model': 'unverified'}])
    finally:
        service.close()
        store.db.close()
    reopened = Store(path)
    try:
        assert reopened.workforce()[0]['id'] == ident
    finally:
        reopened.db.close()


def test_swarm_runs_as_durable_parent_and_returns_ordered_results(tmp_path):
    store = Store(tmp_path / "state.sqlite")
    service = TaskService(Settings(), store=store)
    service._delegate_for_job = lambda parent, cancel, prompt, role, **kwargs: json.dumps({"child_job_id": prompt, "role": role, "result": prompt})
    try:
        ident = service.start_swarm([{"role": "analyst", "prompt": "first"}, {"role": "reviewer", "prompt": "second"}], 5)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            row = service.status(ident)
            if row["state"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.05)
        assert row["state"] == "completed", row.get("error")
        assert [child["result"] for child in json.loads(row["result"])["children"]] == ["first", "second"]
    finally:
        service.close()
        store.db.close()


def test_swarm_persists_free_policy_and_shared_request_budget(tmp_path):
    store = Store(tmp_path / "state.sqlite")
    service = TaskService(Settings(allow_paid=True), store=store)
    service.start = lambda: None
    try:
        ident = service.start_swarm([{"role": "reviewer", "prompt": "Review fixture"}], 4)
        status = service.swarm_status(ident)
        policy = json.loads(status["job"]["policy_json"])
        assert policy["mode"] == "FREE" and policy["allow_paid"] is False
        assert policy["max_cost_usd"] == 0
        assert status["budget"]["limit_count"] == 4
        with pytest.raises(ValueError):
            service.start_swarm([{"role": "reviewer", "prompt": "fixture"}], True)
        with pytest.raises(ValueError):
            service.start_swarm([{"role": "reviewer", "prompt": "fixture"}], 4, 0)
        with pytest.raises(ValueError):
            service.start_swarm([{"role": "", "prompt": "fixture"}], 4)
    finally:
        service.close()
        store.db.close()


def test_swarm_creation_rolls_back_both_allowances_if_job_insert_fails(tmp_path):
    store = Store(tmp_path / "state.sqlite")
    service = TaskService(Settings(), store=store)
    service.start = lambda: None
    try:
        store.db.execute("CREATE TRIGGER fail_swarm BEFORE INSERT ON jobs BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END")
        store.db.commit()
        with pytest.raises(sqlite3.IntegrityError, match="synthetic failure"):
            service.start_swarm([{"role": "reviewer", "prompt": "fixture"}], 4)
        assert store.db.execute("SELECT COUNT(*) FROM request_budgets").fetchone()[0] == 0
        assert store.db.execute("SELECT COUNT(*) FROM token_budgets").fetchone()[0] == 0
        assert store.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    finally:
        service.close()
        store.db.close()


def test_specialist_policy_rejects_unverified_model_and_unsafe_tools(tmp_path):
    store = Store(tmp_path / "policy.sqlite")
    service = TaskService(Settings(provider="omniroute", free_models=["fixture-free"]), store=store)
    service.start = lambda: None
    try:
        with pytest.raises(ValueError, match="configured free"):
            service.start_swarm([{"role": "analyst", "prompt": "fixture", "model": "unknown"}], 2)
        with pytest.raises(ValueError, match="tool permissions"):
            service.start_swarm([{"role": "analyst", "prompt": "fixture", "allowed_tools": ["delegate_task"]}], 2)
        ident = service.start_swarm([{"role": "analyst", "prompt": "fixture", "model": "fixture-free", "allowed_tools": ["read_file"]}], 2)
        task = json.loads(service.status(ident)["policy_json"])["swarm_tasks"][0]
        assert task["model"] == "fixture-free" and task["allowed_tools"] == ["read_file"]
    finally:
        service.close()
        store.db.close()


def test_specialist_tools_and_model_are_enforced_at_runtime(tmp_path):
    store = Store(tmp_path / "runtime-policy.sqlite")
    try:
        settings = Settings(provider="omniroute", model="fixture-free", mode="FREE", free_models=["fixture-free", "other-free"])
        runtime = AgentRuntime(settings, store, tmp_path, allowed_tools=["read_file"], strict_model=True, delegate_handler=lambda **kwargs: "unexpected")
        assert set(runtime.tools.tools) == {"read_file"}
        assert "unknown tool" in runtime.tools.call("delegate_task", {"prompt": "fixture"})
        assert [(route.provider, route.model) for route in runtime.router.routes] == [("omniroute", "fixture-free")]
    finally:
        store.db.close()


def test_shared_context_is_bounded_and_copied_into_each_assignment(tmp_path):
    store = Store(tmp_path / "state.sqlite")
    service = TaskService(Settings(), store=store)
    service.start = lambda: None
    try:
        ident = service.start_swarm([{"role": "analyst", "prompt": "Inspect"}, {"role": "reviewer", "prompt": "Review"}], 4, 9000, "Common facts")
        status = service.swarm_status(ident)
        tasks = json.loads(status["job"]["policy_json"])["swarm_tasks"]
        assert all("Common facts" in item["prompt"] for item in tasks)
        assert tasks[0]["prompt"].endswith("Inspect") and tasks[1]["prompt"].endswith("Review")
        assert status["token_budget"]["limit_count"] == 9000
        with pytest.raises(ValueError):
            service.start_swarm([{"role": "analyst", "prompt": "x" * 10000}], 4, 9000, "context")
    finally:
        service.close()
        store.db.close()


def test_swarm_endpoint_requires_token_and_validates_input(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "test-swarm-token")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = TaskService(Settings(), store=Store(tmp_path / "state.sqlite"))
    server.tasks.start = lambda: None
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/swarms"
    data = json.dumps({"tasks": [{"role": "analyst", "prompt": "fixture"}], "request_limit": 2}).encode()
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=5)
        assert denied.value.code == 401
        headers = {"Authorization": "Bearer test-swarm-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=5) as response:
            ident = json.load(response)["task_id"]
        with urllib.request.urlopen(urllib.request.Request(url + "/" + ident, headers=headers), timeout=5) as response:
            assert json.load(response)["budget"]["limit_count"] == 2
        invalid = json.dumps({"tasks": [], "request_limit": 2}).encode()
        with pytest.raises(urllib.error.HTTPError) as rejected:
            urllib.request.urlopen(urllib.request.Request(url, data=invalid, headers=headers), timeout=5)
        assert rejected.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        server.tasks.close()
        server.tasks.store.db.close()


def test_workforce_deletion_requires_auth_and_preserves_other_teams(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "test-workforce-token")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = TaskService(Settings(), store=Store(tmp_path / "state.sqlite"))
    first = server.tasks.save_workforce("First", [{"role": "analyst", "prompt": "one"}], "")
    second = server.tasks.save_workforce("Second", [{"role": "reviewer", "prompt": "two"}], "")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/workforce/{first}"
    data = json.dumps({"action": "delete"}).encode()
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=5)
        assert denied.value.code == 401
        assert len(server.tasks.store.workforce()) == 2
        headers = {"Authorization": "Bearer test-workforce-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=5) as response:
            assert json.load(response)["deleted"] is True
        assert [item["id"] for item in server.tasks.store.workforce()] == [second]
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=5) as response:
            assert json.load(response)["deleted"] is False
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        server.tasks.close()
        server.tasks.store.db.close()
