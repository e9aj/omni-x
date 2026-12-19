import hashlib
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.config import Settings
from omnix.desktop_server import Handler
from omnix.goal_result_check import check_goal_json_document, check_goal_json_result
from omnix.store import Store
from omnix.task_service import TaskService


@pytest.mark.parametrize(("result", "pointer", "expected", "status"), [
    ('{"a/b":{"~key":[false,3]}}', "/a~1b/~0key/1", "3", "matched"),
    ('{"value":true}', "/value", "1", "different"),
    ('{"value":1}', "/value", "1.0", "matched"),
    ('{"value":null}', "/value", "null", "matched"),
    ('{"value":"ready"}', "/missing", '"ready"', "path_missing"),
    ('[1,2]', "/01", "2", "path_missing"),
    ('{"a":1,"a":2}', "/a", "2", "not_valid_json"),
    ('{"a":NaN}', "/a", "0", "not_valid_json"),
    ('{"a":1e999}', "/a", "0", "not_valid_json"),
    ('not a JSON document', "", '"ready"', "not_valid_json"),
    ('"ready"', "", '"ready"', "matched"),
])
def test_local_json_check(result, pointer, expected, status):
    assert check_goal_json_result(result, pointer, expected) == status


@pytest.mark.parametrize(("pointer", "expected"), [
    ("invalid", "1"), ("/bad~2escape", "1"), ("/x" * 13, "1"), ("", "{}"),
    ("", "[]"), ("", "NaN"), ("", "not-json"), ("", json.dumps("x" * 501)),
])
def test_local_json_check_rejects_invalid_inputs(pointer, expected):
    with pytest.raises(ValueError):
        check_goal_json_result("{}", pointer, expected)


@pytest.mark.parametrize(("actual", "expected", "status"), [
    ("9007199254740993", "9007199254740992.0", "different"),
    ("0.10000000000000001", "0.1", "different"),
    ("1e-999", "0", "different"),
    ("1.00", "1", "matched"),
    ("true", "1.0", "different"),
    ("1e999", "0", "not_valid_json"),
])
def test_goal_numbers_compare_without_float_rounding(actual, expected, status):
    assert check_goal_json_result(actual, "", expected) == status
    assert check_goal_json_document('{"value":' + actual + '}', "",
                                    '{"value":' + expected + '}') == status


def test_goal_json_check_is_authenticated_bound_and_read_only(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "json-check-fixture-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    store = Store()
    service = TaskService(Settings(), store=store)
    goal = store.create_goal("Review local JSON", ["Check the status"])
    store.set_goal_state(goal["id"], "active")
    job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    result = '{"status":"ready","private":"fixture-only"}'
    assert store.finish_job(job, "completed", result=result)
    step = store.advance_goal_after_completed_job(job)["steps"][0]
    digest = hashlib.sha256(result.encode()).hexdigest()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = service
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}/result-check"
        body = {"step_id": step["id"], "job_id": job, "expected_sha256": digest,
                "pointer": "/status", "expected_json": '"ready"'}
        headers = {"Authorization": "Bearer json-check-fixture-token", "Origin": "tauri://localhost",
                   "Content-Type": "application/json"}

        def request(payload, authenticated=True):
            req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                         headers=headers if authenticated else {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5) as response:
                return json.load(response)

        with pytest.raises(urllib.error.HTTPError) as denied:
            request(body, False)
        assert denied.value.code == 401
        check = request(body)["check"]
        assert check == {"goal_id": goal["id"], "step_id": step["id"], "job_id": job, "result_sha256": digest,
                         "status": "matched", "method": "local_json_pointer_check_no_execution"}
        for invalid in ({"expected_sha256": "0" * 64}, {"step_id": "0" * 36},
                        {"expected_json": '"api_key=synthetic-secret"'}, {"extra": 1}):
            with pytest.raises(urllib.error.HTTPError) as rejected:
                request(body | invalid)
            assert rejected.value.code == 400
        assert store.get_goal(goal["id"])["steps"][0]["state"] == "completed"
        assert len(store.jobs()) == 1
        with store.db:
            store.db.execute("UPDATE jobs SET result=? WHERE id=?", ('{"status":"changed"}', job))
        with pytest.raises(urllib.error.HTTPError) as stale:
            request(body)
        assert stale.value.code == 400
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=5)
        service.close(); store.db.close()
