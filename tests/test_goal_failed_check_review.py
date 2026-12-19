import json

import pytest

from omnix.goal_failed_check_review import goal_failed_check_review
from omnix.goal_result_check import goal_json_check_criterion
from omnix.store import Store


def completed_goal(store, result):
    criterion = goal_json_check_criterion("/status", '"ready"')
    goal = store.create_goal("Review a local JSON result", [criterion, "Review the final report"],
                             request_limit=5, token_limit=2000)
    step = goal["steps"][0]
    store.configure_goal_json_check(goal["id"], 0, step["id"], step["criterion_ids"][0], "/status", '"ready"')
    store.set_goal_state(goal["id"], "active")
    job_id = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(job_id)
    assert store.finish_running_job(job_id, "completed", result=result)
    store.advance_goal_after_completed_job(job_id)
    return goal["id"], step["id"], job_id


@pytest.mark.parametrize(("result", "status"), [
    ('{"status":"waiting"}', "different"), ('{"other":1}', "path_missing"), ("not JSON", "not_valid_json"),
])
def test_failed_check_can_be_reviewed_and_rejected_without_dispatch(tmp_path, result, status):
    store = Store(tmp_path / "failed-check.sqlite")
    try:
        goal_id, step_id, job_id = completed_goal(store, result)
        body = {"action": "preview", "step_id": step_id, "job_id": job_id}
        review = goal_failed_check_review(store, goal_id, body)["review"]
        assert review["status"] == status and result not in json.dumps(review)
        before = store.get_goal(goal_id)
        with pytest.raises(ValueError, match="confirmed"):
            goal_failed_check_review(store, goal_id, {**body, "action": "reject", "confirmed": False,
                                                      "review_sha256": review["review_sha256"]})
        saved = goal_failed_check_review(store, goal_id, {**body, "action": "reject", "confirmed": True,
                                                         "review_sha256": review["review_sha256"]})
        assert saved["task_id"] is None and saved["continued"] is False
        goal = saved["goal"]
        assert goal["state"] == "paused" and goal["steps"][0]["state"] == "rejected"
        assert goal["request_budget"] == before["request_budget"] and goal["token_budget"] == before["token_budget"]
        assert store.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1
        suggestion = store.goal_replan_suggestion(goal_id, 0)["revised_criterion"]
        assert status in suggestion
        revised = store.replan_goal_step(goal_id, 0, step_id, job_id, suggestion)
        assert revised["state"] == "paused" and revised["steps"][0]["state"] == "pending"
        assert revised["steps"][0]["prior_job_ids"] == [job_id]
        assert "automatic_json_check" not in revised["steps"][0]
        assert store.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1
    finally:
        store.db.close()


def test_failed_check_rejects_stale_or_now_matching_result(tmp_path):
    store = Store(tmp_path / "stale-check.sqlite")
    try:
        goal_id, step_id, job_id = completed_goal(store, '{"status":"waiting"}')
        body = {"action": "preview", "step_id": step_id, "job_id": job_id}
        digest = goal_failed_check_review(store, goal_id, body)["review"]["review_sha256"]
        with store.db:
            store.db.execute("UPDATE jobs SET result=? WHERE id=?", ('{"status":"different"}', job_id))
        with pytest.raises(ValueError, match="changed"):
            goal_failed_check_review(store, goal_id, {**body, "action": "reject", "confirmed": True, "review_sha256": digest})
        with store.db:
            store.db.execute("UPDATE jobs SET result=? WHERE id=?", ('{"status":"ready"}', job_id))
        with pytest.raises(ValueError, match="has not failed"):
            goal_failed_check_review(store, goal_id, body)
        assert store.get_goal(goal_id)["steps"][0]["state"] == "completed"
        assert store.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1
    finally:
        store.db.close()
