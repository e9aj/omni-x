import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from omnix.config import Settings
from omnix.desktop_server import DesktopServer, Handler
from omnix.goal_result_check import check_goal_json_document, goal_json_document_criterion
from omnix.store import Store
from omnix.task_service import TaskService


EXPECTED = '{"status":"ready","checks":[true,2]}'
CRITERION = goal_json_document_criterion("/result", EXPECTED)


@pytest.mark.parametrize(("result", "status"), [
    ('{"result":{"checks":[true,2.0],"status":"ready"}}', "matched"),
    ('{"result":{"checks":[1,2],"status":"ready"}}', "different"),
    ('{"result":{"checks":[2,true],"status":"ready"}}', "different"),
    ('{"result":{"checks":[true,2],"status":"ready","extra":1}}', "different"),
    ('{"result":{"status":"ready","status":"bad"}}', "not_valid_json"),
    ('{"other":1}', "path_missing"),
])
def test_exact_structure_check(result, status):
    assert check_goal_json_document(result, "/result", EXPECTED) == status


@pytest.mark.parametrize("expected", ["true", "null", '{"a":1,"a":2}', '{"password":"private"}',
    json.dumps({"a": "x" * 501}), json.dumps([[[[[[[[1]]]]]]]]), json.dumps([0] * 101)])
def test_structured_check_rejects_unsafe_or_excessive_expectations(expected):
    with pytest.raises(ValueError):
        check_goal_json_document("{}", "", expected)


def configure(store, goal):
    step = goal["steps"][0]
    return store.configure_goal_json_check(goal["id"], 0, step["id"], step["criterion_ids"][0],
                                           "/result", EXPECTED, structured=True)


def test_structured_check_recovers_and_continues_only_exact_result(tmp_path, monkeypatch):
    path = tmp_path / "structured.sqlite"
    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    goal = configure(store, store.create_goal("Review local results", [CRITERION, "Review final result"],
                                               request_limit=4, token_limit=4000))
    store.set_goal_state(goal["id"], "active")
    first = service._queue_goal_step(store.get_goal(goal["id"]))
    assert store.finish_job(first, "completed", result='{"result":{"status":"ready","checks":[true,2]}}')
    service.close()
    store.db.close()
    recovered = Store(path)
    service = TaskService(Settings(mode="FREE"), store=recovered)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        service._recover_goal_execution()
        service._recover_goal_execution()
        current = recovered.get_goal(goal["id"])
        assert current["current_step"] == 1 and current["steps"][0]["state"] == "accepted"
        assert recovered.goal_evidence_bindings(goal["id"])[0]["status"] == "current"
        assert len(recovered.jobs(10)) == 2
        assert current["request_budget"]["limit_count"] == 4
        with recovered.db:
            steps = current["steps"]
            steps[0]["automatic_json_check"]["expected_json"] = '{"status":"changed"}'
            recovered.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
        assert recovered.goal_evidence_bindings(goal["id"])[0]["status"] == "changed_or_missing"
        with pytest.raises(ValueError, match="earlier owner evidence"):
            recovered.goal_prior_evidence_context(goal["id"], 1)
    finally:
        service.close()
        recovered.db.close()


def test_mismatch_stops_and_scalar_mode_cannot_accept_structure(tmp_path, monkeypatch):
    store = Store(tmp_path / "mismatch.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = store.create_goal("Review local results", [CRITERION, "Review final result"])
        step = goal["steps"][0]
        with pytest.raises(ValueError):
            store.configure_goal_json_check(goal["id"], 0, step["id"], step["criterion_ids"][0], "/result", EXPECTED)
        configure(store, goal)
        store.set_goal_state(goal["id"], "active")
        first = service._queue_goal_step(store.get_goal(goal["id"]))
        assert store.finish_job(first, "completed", result='{"result":{"status":"ready","checks":[false,2]}}')
        settled = store.advance_goal_after_completed_job(first)
        assert service._queue_goal_cursor_if_ready(settled) is None
        assert store.get_goal(goal["id"])["steps"][0]["state"] == "completed"
        assert len(store.jobs(10)) == 1
    finally:
        service.close()
        store.db.close()


def test_worker_continues_only_after_configured_structure_matches(tmp_path):
    store = Store(tmp_path / "worker.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store,
                          executor=lambda _prompt, _session: '{"result":{"status":"ready","checks":[true,2]}}')
    try:
        goal = configure(store, store.create_goal("Review local results", [CRITERION, "Review final result"]))
        service.goal_action(goal["id"], "start")
        deadline = time.monotonic() + 5
        current = store.get_goal(goal["id"])
        while time.monotonic() < deadline and current["steps"][1]["state"] != "completed":
            time.sleep(0.01)
            current = store.get_goal(goal["id"])
        assert [step["state"] for step in current["steps"]] == ["accepted", "completed"]
        assert current["current_step"] == 1 and len(store.jobs(10)) == 2
        assert sum(event["kind"] == "goal_json_check_accepted" for event in store.goal_history(goal["id"])) == 1
    finally:
        service.close()
        store.db.close()


def test_structured_configuration_requires_authenticated_exact_fields(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "fixture-structured-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        goal = server.tasks.store.create_goal("Review local results", [CRITERION])
        step = goal["steps"][0]
        payload = {"action": "configure_json_document_check", "step_index": 0, "expected_step_id": step["id"],
                   "expected_criterion_id": step["criterion_ids"][0], "check_pointer": "/result",
                   "check_expected_json": EXPECTED}
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}"
        headers = {"Authorization": "Bearer fixture-structured-token", "Origin": "tauri://localhost",
                   "Content-Type": "application/json"}
        def send(body, authenticated=True):
            req = urllib.request.Request(url, data=json.dumps(body).encode(),
                headers=headers if authenticated else {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5) as response:
                return json.load(response)
        with pytest.raises(urllib.error.HTTPError) as denied:
            send(payload, False)
        assert denied.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as invalid:
            send(payload | {"allow_paid": True})
        assert invalid.value.code == 400
        result = send(payload)
        assert result["task_id"] is None and result["continued"] is False
        assert result["goal"]["steps"][0]["automatic_json_check"]["kind"] == "structured_exact_v1"
        assert not server.tasks.store.jobs(10)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
