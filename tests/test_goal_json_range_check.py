import json
import threading
import urllib.error
import urllib.request

import pytest

from omnix.config import Settings
from omnix.desktop_server import DesktopServer, Handler
from omnix.goal_result_check import check_goal_json_range, goal_json_range_criterion
from omnix.store import Store
from omnix.task_service import TaskService

RANGE = '{"min":0.8,"max":1}'
CRITERION = goal_json_range_criterion("/score", RANGE)


@pytest.mark.parametrize(("value", "status"), [
    ("0.8", "matched"), ("1", "matched"), ("0.9", "matched"), ("0.79", "different"),
    ("true", "different"), ('"0.9"', "different"), ("null", "different"), ("{}", "different"),
])
def test_numeric_range_checks_only_finite_numbers(value, status):
    assert check_goal_json_range('{"score":' + value + "}", "/score", RANGE) == status


@pytest.mark.parametrize("expected", [
    '{"min":2,"max":1}', '{"min":true,"max":1}', '{"min":0,"max":"1"}',
    '{"min":0,"max":NaN}', '{"min":0,"max":1e999}', '{"min":0,"max":1,"extra":2}',
    '{"min":0,"min":1,"max":2}', '{"min":0,"max":1000000000000001}',
])
def test_numeric_range_rejects_invalid_expectations(expected):
    with pytest.raises(ValueError):
        check_goal_json_range('{"score":1}', "/score", expected)


def test_numeric_range_rejects_ambiguous_results_and_bad_pointers():
    assert check_goal_json_range('{"score":0.9,"score":1}', "/score", RANGE) == "not_valid_json"
    assert check_goal_json_range('{"other":1}', "/score", RANGE) == "path_missing"
    with pytest.raises(ValueError):
        check_goal_json_range('{"score":1}', "/~2", RANGE)
    assert check_goal_json_range('{"score":1.00000000000000000001}', "/score", RANGE) == "different"
    assert check_goal_json_range('{"score":0.79999999999999999999}', "/score", RANGE) == "different"


@pytest.mark.parametrize(("score", "accepted"), [(0.9, True), (0.7, False), (True, False)])
def test_owner_configured_range_survives_restart_without_duplicate_dispatch(tmp_path, monkeypatch, score, accepted):
    path = tmp_path / "range.sqlite3"
    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = store.create_goal("Review fixture score", [CRITERION, "Review final result"])
        step = goal["steps"][0]
        with pytest.raises(ValueError, match="exact content-only"):
            store.configure_goal_json_check(goal["id"], 0, step["id"], step["criterion_ids"][0],
                                            "/score", '{"min":0,"max":1}', numeric_range=True)
        response = service.goal_action(goal["id"], "configure_json_range_check", step_index=0,
            expected_step_id=step["id"], expected_criterion_id=step["criterion_ids"][0],
            check_pointer="/score", check_expected_json=RANGE)
        assert response["task_id"] is None and not response["continued"]
        assert not store.jobs(10)
        store.set_goal_state(goal["id"], "active")
        job = service._queue_goal_step(store.get_goal(goal["id"]))
        assert store.finish_job(job, "completed", result=json.dumps({"score": score}))
    finally:
        service.close()
        store.db.close()

    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        service._recover_goal_execution()
        service._recover_goal_execution()
        saved = store.get_goal(goal["id"])
        assert saved["steps"][0]["state"] == ("accepted" if accepted else "completed")
        assert len(store.jobs(10)) == (2 if accepted else 1)
        assert store.goal_evidence_bindings(goal["id"])[0]["status"] == ("current" if accepted else "not_accepted")
    finally:
        service.close()
        store.db.close()

def test_range_configuration_requires_authenticated_exact_request(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "fixture-range-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        goal = server.tasks.store.create_goal("Review fixture score", [CRITERION])
        step = goal["steps"][0]
        payload = {"action": "configure_json_range_check", "step_index": 0,
                   "expected_step_id": step["id"], "expected_criterion_id": step["criterion_ids"][0],
                   "check_pointer": "/score", "check_expected_json": RANGE}
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}"

        def send(body, authenticated=True):
            headers = {"Content-Type": "application/json"}
            if authenticated:
                headers.update({"Authorization": "Bearer fixture-range-token", "Origin": "tauri://localhost"})
            request = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
            with urllib.request.urlopen(request, timeout=5) as response:
                return json.load(response)

        with pytest.raises(urllib.error.HTTPError) as denied:
            send(payload, False)
        assert denied.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as invalid:
            send({**payload, "allow_paid": True})
        assert invalid.value.code == 400
        result = send(payload)
        assert result["task_id"] is None and result["continued"] is False
        assert result["goal"]["steps"][0]["automatic_json_check"]["kind"] == "numeric_range_v1"
        assert not server.tasks.store.jobs(10)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

