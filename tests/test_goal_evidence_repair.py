import hashlib
import json

import pytest

from omnix.config import Settings
from omnix.goal_evidence_repair import goal_evidence_repair
from omnix.store import Store
from omnix.task_service import TaskService


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def changed(tmp_path):
    store = Store(tmp_path / "repair.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store, workspace=tmp_path)
    goal = store.create_goal("Review local evidence", ["Review first", "Review second"])
    store.set_goal_state(goal["id"], "active")
    job = store.queue_goal_step(goal["id"], 0, {"mode": "FREE"})
    original = "Original result was reviewed."
    assert store.finish_job(job, "completed", result=original)
    step = store.advance_goal_after_completed_job(job)["steps"][0]
    store.accept_goal_step(goal["id"], 0, "Original owner evidence.", step["criterion_ids"],
        expected_step_id=step["id"], expected_job_id=job, result_sha256=digest(original), result_excerpt=original)
    store.stop_goal(goal["id"], "paused")
    current = "Changed result now requires review."
    with store.db:
        store.db.execute("UPDATE jobs SET result=? WHERE id=?", (current, job))
    body = {"action": "preview", "goal_id": goal["id"], "step_index": 0, "step_id": step["id"], "job_id": job,
            "result_sha256": digest(current), "excerpt": current, "evidence": "Owner reviewed the changed result and downstream impact."}
    try:
        yield store, service, body
    finally:
        service.close(); store.db.close()


def test_exact_review_preserves_prior_evidence_and_does_not_continue(changed):
    store, service, body = changed
    before = store.get_goal(body["goal_id"])
    assert store.goal_evidence_bindings(body["goal_id"])[0]["status"] == "changed_or_missing"
    preview = goal_evidence_repair(service, body)
    assert store.get_goal(body["goal_id"]) == before
    save = body | {"action": "save", "review_sha256": preview["review_sha256"], "confirmed": True}
    result = goal_evidence_repair(service, save)
    goal = result["goal"]
    assert result["continued"] is False and goal["state"] == "paused" and goal["current_step"] == 1
    assert goal["steps"][0]["evidence_revisions"][0]["evidence"] == "Original owner evidence."
    assert goal["steps"][0]["result_binding"]["result_sha256"] == body["result_sha256"]
    assert store.goal_evidence_bindings(body["goal_id"])[0]["status"] == "current"
    assert len(store.jobs()) == 1
    with pytest.raises(ValueError):
        goal_evidence_repair(service, save)


def test_stale_result_policy_and_automatic_binding_fail_closed(changed):
    store, service, body = changed
    preview = goal_evidence_repair(service, body)
    save = body | {"action": "save", "review_sha256": preview["review_sha256"], "confirmed": True}
    with pytest.raises(ValueError):
        goal_evidence_repair(service, save | {"confirmed": False})
    with store.db:
        store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("another result", body["job_id"]))
    with pytest.raises(ValueError, match="changed"):
        goal_evidence_repair(service, save)
    with store.db:
        store.db.execute("UPDATE jobs SET result=?,policy_json='{}' WHERE id=?", (body["excerpt"], body["job_id"]))
    with pytest.raises(ValueError, match="goal-owned"):
        goal_evidence_repair(service, body)
    row = store.db.execute("SELECT steps_json FROM goals WHERE id=?", (body["goal_id"],)).fetchone()
    steps = json.loads(row[0]); steps[0]["result_binding"]["automatic_check_sha256"] = "a" * 64
    with store.db:
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), body["goal_id"]))
        store.db.execute("UPDATE jobs SET policy_json=? WHERE id=?", (json.dumps({"goal_id": body["goal_id"], "goal_step_id": body["step_id"]}), body["job_id"]))
    with pytest.raises(ValueError, match="automatic evidence check"):
        goal_evidence_repair(service, body)


@pytest.mark.parametrize("override", [{"excerpt": "not in result"}, {"evidence": "api_key=synthetic-secret-value"},
                                     {"step_index": True}, {"extra": True}])
def test_invalid_review_is_not_saved(changed, override):
    store, service, body = changed
    before = store.get_goal(body["goal_id"])
    with pytest.raises(ValueError):
        goal_evidence_repair(service, body | override)
    assert store.get_goal(body["goal_id"]) == before
