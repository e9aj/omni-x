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
        team = store.workforce()[0]
        assert {key: team[key] for key in ('id', 'name', 'shared_context')} == {'id': ident, 'name': 'Review team', 'shared_context': 'Use local context'}
        assert len(team['tasks']) == 1 and {key: team['tasks'][0][key] for key in ('role', 'prompt')} == {'role': 'reviewer', 'prompt': 'Review changes'}
        assert len(team['tasks'][0]['agent_id']) == 36
        assert len(team['revision']) == 64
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


def test_mixed_workforce_requires_explicit_opt_in_and_non_free_mode(tmp_path, monkeypatch):
    import omnix.config as config
    store = Store(tmp_path / "state.sqlite")
    service = TaskService(Settings(provider="omniroute", free_models=["fixture-free"]), store=store)
    service.start = lambda: None
    ident = store.save_connection("external", {"kind": "agent", "protocol": "openai-compatible", "endpoint": "https://agent.example/v1", "auth": "bearer", "billing": "unknown", "permissions": ["delegate"], "execution_policy": "external-delegation"})
    tasks = [{"role": "local", "prompt": "local", "model": "fixture-free", "allowed_tools": []}, {"role": "remote", "prompt": "remote", "model": "hermes-agent", "connection_id": ident}]
    try:
        saved = service.save_workforce("Mixed", tasks, "context")
        assert store.workforce()[0]["id"] == saved
        monkeypatch.setattr(config, "load_settings", lambda: Settings(mode="FREE"))
        with pytest.raises(ValueError, match="opt-in"):
            service.start_swarm(tasks, 4)
        with pytest.raises(RuntimeError, match="Strict Free"):
            service.start_swarm(tasks, 4, external_allowed=True)
        monkeypatch.setattr(config, "load_settings", lambda: Settings(mode="SMART"))
        job = service.start_swarm(tasks, 4, shared_context="context", external_allowed=True)
        policy = json.loads(service.status(job)["policy_json"])
        assert policy["external_allowed"] is True
        assert policy["mode"] == "FREE" and policy["allow_paid"] is False
        assert all("context" in task["prompt"] for task in policy["swarm_tasks"])
        assert policy["swarm_tasks"][1]["connection_id"] == ident
        with pytest.raises(ValueError, match="local tools"):
            service.start_swarm([{**tasks[1], "allowed_tools": ["read_file"]}], 4, external_allowed=True)
        with pytest.raises(ValueError, match="specialist limit"):
            service.start_swarm([{**tasks[1], "prompt": "x" * 7990}], 4, shared_context="context", external_allowed=True)
    finally:
        service.close()
        store.db.close()


def test_external_specialist_shares_allowances_and_requires_individual_approval(tmp_path, monkeypatch):
    import omnix.config as config
    import omnix.external_chat_agent as external
    store = Store(tmp_path / "state.sqlite")
    approvals = []
    service = TaskService(Settings(provider="omniroute"), store=store, approver=lambda action: approvals.append(action) or True)
    service.start = lambda: None
    ident = store.save_connection("external", {"kind": "agent", "protocol": "openai-compatible", "endpoint": "https://agent.example/v1", "auth": "bearer", "billing": "unknown", "permissions": ["delegate"], "execution_policy": "external-delegation"})
    monkeypatch.setattr(config, "load_settings", lambda: Settings(mode="SMART"))
    requests = []
    def delegate(store, connection_id, model, prompt, settings_for, approve):
        assert settings_for().mode == "SMART"
        assert approve("fixture remote delegation")
        requests.append((connection_id, model, prompt))
        return {"answer": "remote result", "trust": "untrusted remote output", "limitations": "remote cost cannot be enforced"}
    monkeypatch.setattr(external, "delegate_chat", delegate)
    try:
        root = service.start_swarm([{"role": "remote", "prompt": "assignment", "model": "hermes-agent", "connection_id": ident}], 1, 1000, "shared", external_allowed=True)
        policy = json.loads(service.status(root)["policy_json"])
        child_policy = {**policy, "specialist_connection_id": ident, "specialist_model": "hermes-agent", "specialist_tools": []}
        child_policy.pop("swarm_tasks")
        child = {"parent_job_id": root, "prompt": policy["swarm_tasks"][0]["prompt"], "policy_json": json.dumps(child_policy)}
        result, _ = service._run_omnix_job(child, threading.Event(), "child")
        assert json.loads(result)["answer"] == "remote result"
        assert requests == [(ident, "hermes-agent", child["prompt"])]
        assert approvals == ["fixture remote delegation"]
        assert store.request_budget(policy["request_budget_id"])["used"] == 1
        assert store.token_budget(policy["request_budget_id"])["unreported"] == 1
        with pytest.raises(RuntimeError, match="allowance exhausted"):
            service._run_omnix_job(child, threading.Event(), "child")
        assert len(requests) == 1
    finally:
        service.close()
        store.db.close()


def test_mixed_team_runs_through_authenticated_endpoint(tmp_path, monkeypatch):
    import omnix.config as config
    import omnix.external_chat_agent as external
    import omnix.task_service as task_module
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "mixed-fixture-token")
    monkeypatch.setattr(config, "load_settings", lambda: Settings(mode="SMART"))
    store = Store(tmp_path / "state.sqlite")
    ident = store.save_connection("remote", {"kind": "agent", "protocol": "openai-compatible", "endpoint": "https://agent.example/v1", "auth": "bearer", "billing": "unknown", "permissions": ["delegate"], "execution_policy": "external-delegation"})
    class NativeRuntime:
        def __init__(self, settings, runtime_store, workspace, approver, **kwargs):
            assert kwargs["allowed_tools"] == []
            assert settings.mode == "FREE" and settings.model == "fixture-free"
            self.store = runtime_store
            self.budget = kwargs["request_budget_id"]
        def run(self, prompt, session):
            assert self.store.reserve_request_budget(self.budget)
            return "local result", None
    monkeypatch.setattr(task_module, "AgentRuntime", NativeRuntime)
    remote_calls = []
    def remote(store, connection_id, model, prompt, settings_for, approve):
        assert approve("synthetic external request")
        remote_calls.append((connection_id, model, prompt))
        return {"answer": "remote result", "trust": "untrusted remote output", "limitations": "remote costs not enforced"}
    monkeypatch.setattr(external, "delegate_chat", remote)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = TaskService(Settings(provider="omniroute", model="fixture-free", free_models=["fixture-free"]), store=store, approver=lambda _: True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    headers = {"Authorization": "Bearer mixed-fixture-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
    base = f"http://127.0.0.1:{server.server_port}/v1/swarms"
    body = {"tasks": [{"role": "local", "prompt": "inspect", "model": "fixture-free", "allowed_tools": []}, {"role": "remote", "prompt": "review", "model": "hermes-agent", "connection_id": ident}], "request_limit": 2, "token_limit": 2000, "shared_context": "synthetic shared facts", "external_allowed": True}
    try:
        with urllib.request.urlopen(urllib.request.Request(base, data=json.dumps(body).encode(), headers=headers), timeout=5) as response:
            job_id = json.load(response)["task_id"]
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            with urllib.request.urlopen(urllib.request.Request(base + "/" + job_id, headers=headers), timeout=5) as response:
                result = json.load(response)
            if result["job"]["state"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.05)
        assert result["job"]["state"] == "completed", result["job"].get("error")
        assert result["budget"]["used"] == 2
        assert len(remote_calls) == 1 and "synthetic shared facts" in remote_calls[0][2]
        assert {child["role"] for child in result["children"]} == {"local", "remote"}
        assert all(child["state"] == "completed" for child in result["children"])
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        server.tasks.close()
        server.tasks.store.db.close()
        store.db.close()


def test_external_specialist_stop_does_not_claim_remote_termination(tmp_path, monkeypatch):
    import omnix.config as config
    import omnix.external_chat_agent as external
    store = Store(tmp_path / "state.sqlite")
    service = TaskService(Settings(provider="omniroute"), store=store, approver=lambda _: True)
    service.start = lambda: None
    ident = store.save_connection("external", {"kind": "agent", "protocol": "openai-compatible", "endpoint": "https://agent.example/v1", "auth": "bearer", "billing": "unknown", "permissions": ["delegate"], "execution_policy": "external-delegation"})
    monkeypatch.setattr(config, "load_settings", lambda: Settings(mode="SMART"))
    cancel = threading.Event()
    calls = []
    def delegate(_store, _id, _model, _prompt, _settings, approve):
        assert approve("synthetic external request")
        calls.append("sent")
        cancel.set()
        return {"answer": "remote response"}
    monkeypatch.setattr(external, "delegate_chat", delegate)
    try:
        root = service.start_swarm([{"role": "remote", "prompt": "fixture", "model": "hermes-agent", "connection_id": ident}], 1, 1000, external_allowed=True)
        policy = json.loads(service.status(root)["policy_json"])
        policy.update({"specialist_connection_id": ident, "specialist_model": "hermes-agent", "specialist_tools": []})
        policy.pop("swarm_tasks")
        with pytest.raises(RuntimeError, match="external work may continue"):
            service._run_omnix_job({"parent_job_id": root, "prompt": "fixture", "policy_json": json.dumps(policy)}, cancel, "child")
        assert calls == ["sent"]
    finally:
        service.close()
        store.db.close()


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


def test_workforce_update_is_authenticated_validated_and_rejects_stale_edits(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "fixture-workforce-token")
    store = Store(tmp_path / "workforce.sqlite")
    service = TaskService(Settings(), store=store)
    ident = service.save_workforce("Original", [{"role": "reviewer", "prompt": "Review"}], "context")
    other = service.save_workforce("Other", [{"role": "analyst", "prompt": "Analyse"}], "")
    original = next(team for team in store.workforce() if team["id"] == ident)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = service
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/workforce/{ident}"
    headers = {"Authorization": "Bearer fixture-workforce-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
    body = {"action": "update", "name": "Updated", "tasks": [{"role": "reviewer", "prompt": "Review carefully"}], "shared_context": "new context", "revision": original["revision"]}
    def post(payload, request_headers):
        request = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=request_headers, method="POST")
        return urllib.request.urlopen(request, timeout=5)
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            post(body, {"Content-Type": "application/json"})
        assert denied.value.code == 401
        with post(body, headers) as response:
            assert json.load(response)["updated"] is True
        updated = next(team for team in store.workforce() if team["id"] == ident)
        assert updated["name"] == "Updated" and updated["revision"] != original["revision"]
        with pytest.raises(urllib.error.HTTPError) as stale:
            post({**body, "name": "Lost update"}, headers)
        assert stale.value.code == 400
        assert b"changed since" in stale.value.read()
        invalid = {**body, "revision": updated["revision"], "tasks": [{"role": "reviewer", "prompt": "Review", "model": "unverified"}]}
        with pytest.raises(urllib.error.HTTPError) as denied_model:
            post(invalid, headers)
        assert denied_model.value.code == 400
        teams = store.workforce()
        assert next(team for team in teams if team["id"] == ident) == updated
        assert next(team for team in teams if team["id"] == other)["name"] == "Other"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        service.close()
        store.db.close()


def test_concurrent_workforce_edits_allow_only_one_writer(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    database = tmp_path / "concurrent-workforce.sqlite"
    first = Store(database)
    second = Store(database)
    ident = first.save_workforce("Original", [{"role": "reviewer", "prompt": "Review"}], "")
    revision = first.workforce()[0]["revision"]
    gate = threading.Barrier(2)
    def update(store, name):
        gate.wait(timeout=3)
        try:
            store.update_workforce(ident, name, [{"role": "reviewer", "prompt": "Review"}], "", revision)
            return "updated"
        except ValueError:
            return "stale"
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(update, first, "First"), pool.submit(update, second, "Second")]
            assert sorted(future.result(timeout=5) for future in results) == ["stale", "updated"]
        assert first.workforce()[0]["name"] in {"First", "Second"}
    finally:
        first.db.close()
        second.db.close()


def test_workforce_aba_does_not_revalidate_stale_revision_or_discard_unknown_fields(tmp_path):
    store = Store(tmp_path / 'workforce-aba.sqlite')
    tasks = [{'role': 'reviewer', 'prompt': 'Review'}]
    try:
        ident = store.save_workforce('Original', tasks, '')
        row = store.db.execute('SELECT definition_json FROM workforce WHERE id=?', (ident,)).fetchone()
        legacy = json.loads(row['definition_json'])
        legacy['custom_extension_data'] = {'keep': 'unchanged'}
        with store.db:
            store.db.execute('UPDATE workforce SET definition_json=? WHERE id=?', (json.dumps(legacy), ident))
        original = store.workforce()[0]
        store.update_workforce(ident, 'Changed', tasks, '', original['revision'])
        changed = store.workforce()[0]
        store.update_workforce(ident, 'Original', tasks, '', changed['revision'])
        restored = store.workforce()[0]
        assert restored['revision'] != original['revision']
        assert restored['custom_extension_data'] == {'keep': 'unchanged'}
        assert '_omnix_revision_token' not in restored
        with pytest.raises(ValueError, match='changed since'):
            store.update_workforce(ident, 'Stale overwrite', tasks, '', original['revision'])
        assert store.workforce()[0] == restored
    finally:
        store.db.close()


def test_workforce_conflicting_reserved_metadata_fails_without_data_loss(tmp_path):
    store = Store(tmp_path / 'workforce-collision.sqlite')
    tasks = [{'role': 'reviewer', 'prompt': 'Review'}]
    try:
        ident = store.save_workforce('Original', tasks, '')
        definition = {'tasks': tasks, 'shared_context': '', '_omnix_revision_token': {'legacy': 'keep'}}
        with store.db:
            store.db.execute('UPDATE workforce SET definition_json=? WHERE id=?', (json.dumps(definition), ident))
        original = store.workforce()[0]
        with pytest.raises(ValueError, match='conflicting internal'):
            store.update_workforce(ident, 'Changed', tasks, '', original['revision'])
        assert store.workforce()[0] == original
    finally:
        store.db.close()
