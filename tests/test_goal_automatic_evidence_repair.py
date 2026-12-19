import hashlib
import json

import pytest

from omnix.config import Settings
from omnix.goal_evidence_repair import goal_evidence_repair
from omnix.goal_result_check import goal_json_check_criterion
from omnix.store import Store
from omnix.task_service import TaskService


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def changed_automatic(tmp_path, monkeypatch):
    store = Store(tmp_path / "auto-repair.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store, workspace=tmp_path)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = store.create_goal("Review local output", [goal_json_check_criterion("/status", '"ready"'), "Review result"])
        step = goal["steps"][0]
        goal = store.configure_goal_json_check(goal["id"], 0, step["id"], step["criterion_ids"][0], "/status", '"ready"')
        store.set_goal_state(goal["id"], "active")
        first = service._queue_goal_step(store.get_goal(goal["id"]))
        assert store.finish_job(first, "completed", result='{"status":"ready","detail":"original"}')
        store.advance_goal_after_completed_job(first)
        assert store.auto_verify_goal_result(goal["id"])
        second = service._queue_goal_step(store.get_goal(goal["id"]))
        result = "The downstream result was reviewed."
        assert store.finish_job(second, "completed", result=result)
        done = store.advance_goal_after_completed_job(second)
        last = done["steps"][1]
        store.accept_goal_step(goal["id"], 1, "Owner reviewed downstream result.", last["criterion_ids"],
            expected_step_id=last["id"], expected_job_id=second, result_sha256=digest(result), result_excerpt=result)
        changed = '{"status":"ready","detail":"corrected"}'
        with store.db:
            store.db.execute("UPDATE jobs SET result=? WHERE id=?", (changed, first))
        body = {"action": "preview", "goal_id": goal["id"], "step_index": 0, "step_id": step["id"],
                "job_id": first, "result_sha256": digest(changed), "excerpt": '"status":"ready"',
                "evidence": "Owner reviewed the corrected detail and downstream implications."}
        yield store, service, body
    finally:
        service.close()
        store.db.close()


def test_unchanged_check_can_be_reviewed_without_dispatch(changed_automatic):
    store, service, body = changed_automatic
    before = store.get_goal(body["goal_id"])
    assert before["state"] == "completed"
    assert store.goal_evidence_bindings(body["goal_id"])[0]["status"] == "changed_or_missing"
    preview = goal_evidence_repair(service, body)
    original_binding = before["steps"][0]["result_binding"]
    assert preview["automatic_check_sha256"] == original_binding["automatic_check_sha256"]
    assert store.get_goal(body["goal_id"]) == before
    save = body | {"action": "save", "review_sha256": preview["review_sha256"], "confirmed": True}
    result = goal_evidence_repair(service, save)
    step = result["goal"]["steps"][0]
    assert result["continued"] is False and result["goal"]["state"] == "completed"
    assert step["evidence"] == before["steps"][0]["evidence"]
    assert step["result_binding"]["automatic_check_sha256"] == original_binding["automatic_check_sha256"]
    assert step["evidence_revisions"][0]["result_binding"] == original_binding
    assert step["evidence_revisions"][0]["review_note"] == body["evidence"]
    assert store.goal_evidence_bindings(body["goal_id"])[1]["status"] == "upstream_review_required"
    assert len(store.jobs()) == 2
    with pytest.raises(ValueError):
        goal_evidence_repair(service, save)


def test_changed_result_or_check_cannot_be_reapproved(changed_automatic):
    store, service, body = changed_automatic
    preview = goal_evidence_repair(service, body)
    save = body | {"action": "save", "review_sha256": preview["review_sha256"], "confirmed": True}
    wrong = '{"status":"wrong"}'
    with store.db:
        store.db.execute("UPDATE jobs SET result=? WHERE id=?", (wrong, body["job_id"]))
    with pytest.raises(ValueError):
        goal_evidence_repair(service, save)
    with pytest.raises(ValueError, match="no longer matches"):
        goal_evidence_repair(service, body | {"result_sha256": digest(wrong), "excerpt": '"status":"wrong"'})
    with store.db:
        store.db.execute("UPDATE jobs SET result=? WHERE id=?", ('{"status":"ready","detail":"corrected"}', body["job_id"]))
        row = store.db.execute("SELECT steps_json FROM goals WHERE id=?", (body["goal_id"],)).fetchone()
        steps = json.loads(row[0])
        steps[0]["automatic_json_check"]["expected_json"] = '"wrong"'
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), body["goal_id"]))
    with pytest.raises(ValueError, match="automatic evidence check"):
        goal_evidence_repair(service, save)
