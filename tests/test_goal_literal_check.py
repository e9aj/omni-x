import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from omnix.config import Settings
from omnix.desktop_server import DesktopServer, Handler
from omnix.goal_failed_check_review import goal_failed_check_review
from omnix.goal_result_check import check_goal_literal_text, goal_literal_text_criterion
from omnix.store import Store
from omnix.task_service import TaskService


LITERAL = "Review complete café"
EXPECTED = json.dumps(LITERAL, ensure_ascii=False)
CRITERION = goal_literal_text_criterion("", EXPECTED)


def configure(store, goal):
    step = goal["steps"][0]
    return store.configure_goal_json_check(goal["id"], 0, step["id"], step["criterion_ids"][0],
                                          "", EXPECTED, literal_text=True)


def test_literal_check_is_exact_bounded_and_never_interprets_patterns():
    assert check_goal_literal_text("Result: " + LITERAL, "", EXPECTED) == "matched"
    assert check_goal_literal_text(LITERAL.lower(), "", EXPECTED) == "different"
    assert check_goal_literal_text("anything", "", '"[a-z]+.*"') == "different"
    for pointer, expected in [("/x", EXPECTED), ("", '"short"'), ("", '"abc\\nabcdef"'),
                              ("", "12345678"), ("", json.dumps("x" * 201)), ("", '"\\ud800abcdefg"')]:
        with pytest.raises(ValueError):
            check_goal_literal_text("result", pointer, expected)
    with pytest.raises(ValueError):
        check_goal_literal_text("x" * 100_001, "", EXPECTED)


def test_only_exact_owner_configured_criterion_can_advance_and_recover(tmp_path, monkeypatch):
    path = tmp_path / "literal.sqlite"
    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    goal = store.create_goal("Review local output", [CRITERION, "Review final report"])
    try:
        with pytest.raises(ValueError, match="content-only"):
            wrong = store.create_goal("Review external work", ["Verify the report on disk"])
            configure(store, wrong)
        goal = configure(store, goal)
        assert store.jobs(10) == []
        store.set_goal_state(goal["id"], "active")
        first = service._queue_goal_step(store.get_goal(goal["id"]))
        assert store.finish_job(first, "completed", result="Result: " + LITERAL)
        store.advance_goal_after_completed_job(first)
    finally:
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
        assert current["steps"][0]["result_binding"]["automatic_check_sha256"]
        assert recovered.goal_evidence_bindings(goal["id"])[0]["status"] == "current"
        assert len(recovered.jobs(10)) == 2
        with recovered.db:
            steps = current["steps"]
            steps[0]["automatic_json_check"]["expected_json"] = '"Another literal"'
            recovered.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
        assert recovered.goal_evidence_bindings(goal["id"])[0]["status"] == "changed_or_missing"
    finally:
        service.close()
        recovered.db.close()


def test_mismatch_can_be_reviewed_without_dispatch(tmp_path, monkeypatch):
    store = Store(tmp_path / "mismatch.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = configure(store, store.create_goal("Review local output", [CRITERION]))
        store.set_goal_state(goal["id"], "active")
        job = service._queue_goal_step(store.get_goal(goal["id"]))
        assert store.finish_job(job, "completed", result="Review still pending")
        settled = store.advance_goal_after_completed_job(job)
        assert service._queue_goal_cursor_if_ready(settled) is None
        step = goal["steps"][0]
        body = {"action": "preview", "step_id": step["id"], "job_id": job}
        review = goal_failed_check_review(store, goal["id"], body)["review"]
        assert review["status"] == "different"
        result = goal_failed_check_review(store, goal["id"], {**body, "action": "reject", "confirmed": True,
                                                              "review_sha256": review["review_sha256"]})
        assert result["goal"]["state"] == "paused" and result["continued"] is False
        assert len(store.jobs(10)) == 1
    finally:
        service.close()
        store.db.close()


def test_local_worker_continues_only_after_literal_match(tmp_path):
    store = Store(tmp_path / "worker.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store,
                          executor=lambda _prompt, _session: "Result: " + LITERAL)
    try:
        goal = configure(store, store.create_goal("Review local output", [CRITERION, "Owner reviews final report"]))
        service.goal_action(goal["id"], "start")
        deadline = time.monotonic() + 5
        current = store.get_goal(goal["id"])
        while time.monotonic() < deadline and current["steps"][1]["state"] != "completed":
            time.sleep(0.01)
            current = store.get_goal(goal["id"])
        assert [step["state"] for step in current["steps"]] == ["accepted", "completed"]
        assert current["state"] == "active" and current["current_step"] == 1
        assert len(store.jobs(10)) == 2
        assert sum(event["kind"] == "goal_text_check_accepted" for event in store.goal_history(goal["id"])) == 1
    finally:
        service.close()
        store.db.close()


def test_literal_configuration_requires_authenticated_exact_request(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-literal-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        goal = server.tasks.store.create_goal("Review local text", [CRITERION])
        step = goal["steps"][0]
        body = {"action": "configure_text_check", "step_index": 0, "expected_step_id": step["id"],
                "expected_criterion_id": step["criterion_ids"][0], "check_pointer": "", "check_expected_json": EXPECTED}
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}"

        def send(payload, token="synthetic-literal-token"):
            request = urllib.request.Request(url, json.dumps(payload).encode(), method="POST", headers={
                "Authorization": "Bearer " + token, "Origin": "tauri://localhost", "Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=5) as response:
                return json.load(response)

        with pytest.raises(urllib.error.HTTPError):
            send(body, "wrong")
        with pytest.raises(urllib.error.HTTPError):
            send({**body, "extra": True})
        response = send(body)
        assert response["continued"] is False and response["task_id"] is None
        assert response["goal"]["steps"][0]["automatic_json_check"]["kind"] == "literal_text_v1"
        assert server.tasks.store.jobs(10) == []
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
