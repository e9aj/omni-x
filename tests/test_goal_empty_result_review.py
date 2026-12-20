import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from omnix.config import Settings
from omnix.goal_empty_result_review import empty_result_review
from omnix.store import Store
from omnix.task_service import TaskService


@pytest.fixture
def setup(tmp_path):
    store = Store(tmp_path / "empty-result.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    goal = store.create_goal("Review a local fixture", ["Produce a verifiable result"], request_limit=5, token_limit=2000)
    store.set_goal_state(goal["id"], "active")
    job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(job)
    assert store.finish_running_job(job, "completed", result="  \n")
    store.advance_goal_after_completed_job(job)
    try:
        yield service, store, (goal["id"], 0, goal["steps"][0]["id"], job)
    finally:
        service.close()
        store.db.close()


def test_review_reject_revise_preserves_history_without_dispatch(setup):
    service, store, args = setup
    goal_id, index, step_id, job_id = args
    before = store.get_goal(goal_id)
    assert before["state"] == "paused" and before["steps"][0]["state"] == "completed"
    assert store.advance_goal_after_completed_job(job_id) is None
    assert store.db.execute("SELECT count(*) FROM events WHERE task_id=? AND kind='goal_empty_result_paused'", (goal_id,)).fetchone()[0] == 1
    review = empty_result_review(service, goal_id, "preview_empty_result", index, step_id, job_id)["review"]
    assert review["tree_status"] == "settled" and "  \n" not in json.dumps(review)
    assert store.get_goal(goal_id) == before
    with pytest.raises(ValueError, match="Invalid"):
        empty_result_review(service, goal_id, "reject_empty_result", index, step_id, job_id)
    result = empty_result_review(service, goal_id, "reject_empty_result", index, step_id, job_id, review["review_sha256"])
    goal = result["goal"]
    assert result["task_id"] is None and result["continued"] is False
    assert goal["state"] == "paused" and goal["steps"][0]["state"] == "rejected"
    assert goal["request_budget"] == before["request_budget"] and goal["token_budget"] == before["token_budget"]
    suggestion = store.goal_replan_suggestion(goal_id, 0)["revised_criterion"]
    assert "no usable result" in suggestion
    revised = store.replan_goal_step(goal_id, 0, step_id, job_id, "Produce a complete verifiable report")
    assert revised["state"] == "paused" and revised["steps"][0]["prior_job_ids"] == [job_id]
    assert store.job(job_id)["state"] == "completed" and len(store.jobs(10)) == 1


def test_review_rejects_changed_output_and_live_specialists(setup):
    service, store, args = setup
    goal_id, index, step_id, job_id = args
    review = empty_result_review(service, goal_id, "preview_empty_result", index, step_id, job_id)["review"]
    with store.db:
        store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("\t", job_id))
    with pytest.raises(ValueError, match="changed"):
        empty_result_review(service, goal_id, "reject_empty_result", index, step_id, job_id, review["review_sha256"])
    with store.db:
        store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("actual result", job_id))
    with pytest.raises(ValueError, match="does not have an empty result"):
        empty_result_review(service, goal_id, "preview_empty_result", index, step_id, job_id)
    with store.db:
        store.db.execute("UPDATE jobs SET result=NULL WHERE id=?", (job_id,))
    child = store.create_job("Synthetic child", parent_job_id=job_id)
    with pytest.raises(ValueError, match="settle"):
        empty_result_review(service, goal_id, "preview_empty_result", index, step_id, job_id)
    with store.db:
        store.db.execute("UPDATE jobs SET state='completed',result='child output' WHERE id=?", (child,))
    with service._inflight_lock:
        service._inflight.add(child)
    try:
        with pytest.raises(ValueError, match="settle"):
            empty_result_review(service, goal_id, "preview_empty_result", index, step_id, job_id)
    finally:
        with service._inflight_lock:
            service._inflight.discard(child)


def test_concurrent_rejection_is_single_use(setup):
    service, store, args = setup
    goal_id, index, step_id, job_id = args
    review = empty_result_review(service, goal_id, "preview_empty_result", index, step_id, job_id)["review"]
    def reject(_):
        try:
            empty_result_review(service, goal_id, "reject_empty_result", index, step_id, job_id, review["review_sha256"])
            return True
        except ValueError:
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(reject, range(2))) == [False, True]
    assert len(store.jobs(10)) == 1


def test_replan_rechecks_the_exact_rejected_empty_result(setup):
    service, store, args = setup
    goal_id, index, step_id, job_id = args
    review = empty_result_review(service, goal_id, "preview_empty_result", index, step_id, job_id)["review"]
    empty_result_review(service, goal_id, "reject_empty_result", index, step_id, job_id, review["review_sha256"])
    with store.db:
        store.db.execute("UPDATE jobs SET result='Changed result' WHERE id=?", (job_id,))
    with pytest.raises(ValueError, match="changed"):
        store.goal_replan_suggestion(goal_id, index)
    with pytest.raises(ValueError, match="changed"):
        store.replan_goal_step(goal_id, index, step_id, job_id, "Revised criterion")
    assert store.get_goal(goal_id)["steps"][0]["state"] == "rejected"
