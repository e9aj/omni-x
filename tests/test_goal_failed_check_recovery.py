"""A failed configured check pauses safely and produces only a reviewed local draft."""

import json

import pytest

from omnix.config import Settings
from omnix.goal_failed_check_review import goal_failed_check_review, pause_failed_check
from omnix.goal_result_check import goal_json_check_criterion
from omnix.store import Store
from omnix.task_service import TaskService


def completed_check(store):
    goal = store.create_goal("Review local output", [goal_json_check_criterion("/status", '"ready"'), "Review final output"],
                             request_limit=4, token_limit=4000)
    step = goal["steps"][0]
    store.configure_goal_json_check(goal["id"], 0, step["id"], step["criterion_ids"][0], "/status", '"ready"')
    store.set_goal_state(goal["id"], "active")
    job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.finish_job(job, "completed", result='{"status":"private-observation"}')
    store.advance_goal_after_completed_job(job)
    return goal["id"], step["id"], job


def test_failed_check_pauses_on_restart_then_requires_review_and_separate_resume(tmp_path, monkeypatch):
    path = tmp_path / "recovery.sqlite"
    store = Store(path)
    goal_id, step_id, job = completed_check(store)
    before = store.get_goal(goal_id)
    store.db.close()
    recovered = Store(path)
    service = TaskService(Settings(mode="FREE"), store=recovered)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        service._recover_goal_execution()
        service._recover_goal_execution()
        paused = recovered.get_goal(goal_id)
        assert paused["state"] == "paused" and paused["steps"][0]["state"] == "completed"
        assert paused["request_budget"] == before["request_budget"] and paused["token_budget"] == before["token_budget"]
        assert len(recovered.jobs()) == 1
        assert sum(event["kind"] == "goal_automatic_check_paused" for event in recovered.goal_history(goal_id)) == 1
        body = {"action": "preview", "step_id": step_id, "job_id": job}
        review = goal_failed_check_review(recovered, goal_id, body)["review"]
        saved = goal_failed_check_review(recovered, goal_id, body | {"action": "reject", "confirmed": True,
                                                                      "review_sha256": review["review_sha256"]})
        assert saved["continued"] is False and saved["task_id"] is None
        suggestion = recovered.goal_replan_suggestion(goal_id, 0)["revised_criterion"]
        assert "different" in suggestion and "configured JSON path" in suggestion
        assert "private-observation" not in suggestion
        revised = recovered.replan_goal_step(goal_id, 0, step_id, job, suggestion)
        assert revised["state"] == "paused" and revised["steps"][0]["state"] == "pending"
        assert "automatic_json_check" not in revised["steps"][0]
        assert len(recovered.jobs()) == 1
    finally:
        service.close(); recovered.db.close()


@pytest.mark.parametrize("change", ["result", "check", "cancel"])
def test_failed_check_review_and_draft_reject_changed_evidence(tmp_path, change):
    store = Store(tmp_path / "stale.sqlite")
    try:
        goal_id, step_id, job = completed_check(store)
        body = {"action": "preview", "step_id": step_id, "job_id": job}
        review = goal_failed_check_review(store, goal_id, body)["review"]
        if change == "cancel":
            store.stop_goal(goal_id, "cancelled")
            with pytest.raises(ValueError):
                pause_failed_check(store, goal_id, step_id, job, review["result_sha256"])
            return
        goal_failed_check_review(store, goal_id, body | {"action": "reject", "confirmed": True,
                                                       "review_sha256": review["review_sha256"]})
        with store.db:
            if change == "result":
                store.db.execute("UPDATE jobs SET result=? WHERE id=?", ('{"status":"changed"}', job))
            else:
                row = store.db.execute("SELECT steps_json FROM goals WHERE id=?", (goal_id,)).fetchone()
                steps = json.loads(row[0]); steps[0]["automatic_json_check"]["expected_json"] = '"other"'
                store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal_id))
        with pytest.raises(ValueError):
            store.goal_replan_suggestion(goal_id, 0)
        assert len(store.jobs()) == 1
    finally:
        store.db.close()
