"""Owner-configured JSON checks remain bounded, durable and fail closed."""
import json
import time
import threading
import urllib.error
import urllib.request

import pytest

from omnix.config import Settings
from omnix.desktop_server import DesktopServer, Handler
from omnix.goal_result_check import goal_json_check_criterion
from omnix.store import Store
from omnix.task_service import TaskService


def configure(store, goal, index=0, pointer="/status", expected='"ready"'):
    step = goal["steps"][index]
    return store.configure_goal_json_check(goal["id"], index, step["id"], step["criterion_ids"][0], pointer, expected)


CRITERION = goal_json_check_criterion("/status", '"ready"')


def completed_first(store, service, goal, result):
    store.set_goal_state(goal["id"], "active")
    job = service._queue_goal_step(store.get_goal(goal["id"]))
    assert store.finish_job(job, "completed", result=result)
    return job, store.advance_goal_after_completed_job(job)


def test_opt_in_check_advances_once_and_preserves_budget_and_binding(tmp_path, monkeypatch):
    store = Store(tmp_path / "automatic.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = store.create_goal("Review local outputs", [CRITERION, "Review status"], request_limit=4, token_limit=4000)
        goal = configure(store, goal)
        first, settled = completed_first(store, service, goal, '{"status":"ready"}')
        second = service._queue_goal_cursor_if_ready(settled)
        assert second and second != first
        assert service._queue_goal_cursor_if_ready(store.get_goal(goal["id"])) is None
        current = store.get_goal(goal["id"])
        assert current["steps"][0]["state"] == "accepted" and current["current_step"] == 1
        assert current["steps"][0]["result_binding"]["automatic_check_sha256"]
        assert store.goal_evidence_bindings(goal["id"])[0]["status"] == "current"
        assert json.loads(store.job(second)["policy_json"])["request_budget_id"] == goal["id"]
        assert len(store.jobs(10)) == 2
        with store.db:
            steps = current["steps"]
            steps[0]["automatic_json_check"]["expected_json"] = '"changed"'
            store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
        assert store.goal_evidence_bindings(goal["id"])[0]["status"] == "changed_or_missing"
        with pytest.raises(ValueError, match="earlier owner evidence"):
            store.goal_prior_evidence_context(goal["id"], 1)
    finally:
        service.close(); store.db.close()


@pytest.mark.parametrize("result", ['{"status":"wrong"}', '{"status":"ready","status":"wrong"}', 'not JSON', 'true'])
def test_mismatch_or_invalid_result_never_advances(tmp_path, monkeypatch, result):
    store = Store(tmp_path / "mismatch.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = configure(store, store.create_goal("Review local outputs", [CRITERION, "Review status"]))
        _, settled = completed_first(store, service, goal, result)
        assert service._queue_goal_cursor_if_ready(settled) is None
        current = store.get_goal(goal["id"])
        assert current["current_step"] == 0 and current["steps"][0]["state"] == "completed"
        assert len(store.jobs(10)) == 1
    finally:
        service.close(); store.db.close()


def test_restart_reconciles_exact_result_without_duplicate_dispatch(tmp_path, monkeypatch):
    path = tmp_path / "recovery.sqlite"
    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    goal = configure(store, store.create_goal("Review local outputs", [CRITERION, "Review status"]))
    first, _ = completed_first(store, service, goal, '{"status":"ready"}')
    service.close(); store.db.close()
    recovered = Store(path)
    service = TaskService(Settings(mode="FREE"), store=recovered)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        service._recover_goal_execution()
        service._recover_goal_execution()
        current = recovered.get_goal(goal["id"])
        assert current["steps"][0]["state"] == "accepted" and current["current_step"] == 1
        assert current["steps"][1]["job_id"] != first
        assert len(recovered.jobs(10)) == 2
    finally:
        service.close(); recovered.db.close()


def test_configuration_is_exact_bounded_and_never_starts_work(tmp_path):
    store = Store(tmp_path / "config.sqlite")
    try:
        goal = store.create_goal("Review local outputs", [CRITERION])
        step = goal["steps"][0]
        for pointer, expected in (("bad", '"ready"'), ("/status", '{}'), ("/status", 'NaN'),
                                  ("/status", '"password=synthetic-secret"')):
            with pytest.raises(ValueError):
                configure(store, goal, pointer=pointer, expected=expected)
        with pytest.raises(ValueError):
            store.configure_goal_json_check(goal["id"], 0, step["id"], "stale", "/status", '"ready"')
        configured = configure(store, goal)
        store.set_goal_state(goal["id"], "active")
        with pytest.raises(ValueError, match="pause"):
            configure(store, configured)
        assert store.jobs(10) == []
        store.stop_goal(goal["id"], "paused")
        cleared = configure(store, configured, pointer=None, expected=None)
        assert "automatic_json_check" not in cleared["steps"][0]
    finally:
        store.db.close()


def test_external_work_claim_cannot_be_auto_accepted(tmp_path):
    store = Store(tmp_path / "content-only.sqlite")
    try:
        goal = store.create_goal("Review local outputs", ["Write and verify the report on disk"])
        with pytest.raises(ValueError, match="content-only"):
            configure(store, goal)
        assert "automatic_json_check" not in store.get_goal(goal["id"])["steps"][0]
        assert store.jobs(10) == []
    finally:
        store.db.close()


def test_real_queue_completes_only_preapproved_matching_milestones(tmp_path):
    store = Store(tmp_path / "queue.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store,
                          executor=lambda _prompt, _session: '{"status":"ready"}')
    try:
        second_criterion = goal_json_check_criterion("/other", '"ready"')
        goal = store.create_goal("Review local outputs", [CRITERION, second_criterion, "Confirm status"])
        goal = configure(store, goal, index=0)
        goal = configure(store, goal, index=1, pointer="/other")
        service._executor = lambda _prompt, _session: '{"status":"ready","other":"ready"}'
        service.goal_action(goal["id"], "start")
        deadline = time.monotonic() + 5
        current = store.get_goal(goal["id"])
        while time.monotonic() < deadline and current["steps"][2]["state"] != "completed":
            time.sleep(0.01)
            current = store.get_goal(goal["id"])
        assert [step["state"] for step in current["steps"]] == ["accepted", "accepted", "completed"]
        assert current["state"] == "active" and current["current_step"] == 2
        assert len(store.jobs(10)) == 3
        assert sum(event["kind"] == "goal_json_check_accepted" for event in store.goal_history(goal["id"])) == 2
    finally:
        service.close(); store.db.close()


def test_configure_endpoint_requires_auth_and_rejects_extra_fields(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-auto-check-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        goal = server.tasks.store.create_goal("Review local outputs", [CRITERION])
        step = goal["steps"][0]
        body = {"action": "configure_json_check", "step_index": 0, "expected_step_id": step["id"],
                "expected_criterion_id": step["criterion_ids"][0], "check_pointer": "/status", "check_expected_json": '"ready"'}
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}"
        headers = {"Authorization": "Bearer synthetic-auto-check-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
        def send(payload, authenticated=True):
            request = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers if authenticated else {"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=5) as response:
                return json.load(response)
        with pytest.raises(urllib.error.HTTPError) as denied:
            send(body, False)
        assert denied.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as invalid:
            send(body | {"allow_paid": True})
        assert invalid.value.code == 400
        response = send(body)
        assert response["task_id"] is None and response["continued"] is False
        assert response["goal"]["steps"][0]["automatic_json_check"]["criterion_id"] == step["criterion_ids"][0]
        assert server.tasks.store.jobs(10) == []
    finally:
        server.shutdown(); thread.join(timeout=5); server.server_close()


def test_matched_sensitive_result_pauses_without_retaining_evidence(tmp_path, monkeypatch):
    store = Store(tmp_path / "sensitive.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = configure(store, store.create_goal("Review local outputs", [CRITERION, "Review status"]))
        _, settled = completed_first(store, service, goal, '{"status":"ready","note":"api_key=synthetic-secret"}')
        assert service._queue_goal_cursor_if_ready(settled) is None
        current = store.get_goal(goal["id"])
        assert current["state"] == "paused" and current["current_step"] == 0
        assert current["steps"][0]["state"] == "completed"
        assert "result_binding" not in current["steps"][0]
        events = store.goal_history(goal["id"])
        assert sum(e["kind"] == "goal_sensitive_evidence_paused" for e in events) == 1
        assert all("synthetic-secret" not in e["detail"] for e in events)
        assert service._queue_goal_cursor_if_ready(current) is None
        assert len(store.jobs()) == 1
    finally:
        service.close(); store.db.close()


def test_sensitive_pause_rejects_changed_result_and_advanced_goal(tmp_path, monkeypatch):
    import hashlib
    from omnix.goal_failed_check_review import pause_sensitive_check
    store = Store(tmp_path / "sensitive-race.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = configure(store, store.create_goal("Review local outputs", [CRITERION, "Review status"]))
        result = '{"status":"ready","note":"api_key=synthetic-secret"}'
        job, settled = completed_first(store, service, goal, result)
        step = settled["steps"][0]
        assert pause_sensitive_check(store, goal["id"], step["id"], job, "0" * 64) is None
        assert store.get_goal(goal["id"])["state"] == "active"
        digest = hashlib.sha256(result.encode()).hexdigest()
        assert pause_sensitive_check(store, goal["id"], step["id"], job, digest)["state"] == "paused"
        assert pause_sensitive_check(store, goal["id"], step["id"], job, digest) is None
    finally:
        service.close(); store.db.close()
