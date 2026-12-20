"""Short exact JSON results may continue only through an approved content check."""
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


@pytest.mark.parametrize("literal", ["0", "true", "false", "null", '""'])
def test_short_exact_result_continues_once_after_restart(tmp_path, monkeypatch, literal):
    path = tmp_path / "short.sqlite"
    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = store.create_goal("Check local result", [goal_json_check_criterion("", literal), "Review final result"])
        step = goal["steps"][0]
        store.configure_goal_json_check(goal["id"], 0, step["id"], step["criterion_ids"][0], "", literal)
        store.set_goal_state(goal["id"], "active")
        first = service._queue_goal_step(store.get_goal(goal["id"]))
        assert store.finish_job(first, "completed", result=literal)
        store.advance_goal_after_completed_job(first)
        with pytest.raises(ValueError, match="exact result binding"):
            store.accept_goal_step(goal["id"], 0, "Owner reviewed result.", step["criterion_ids"],
                expected_step_id=step["id"], expected_job_id=first, result_sha256=digest(literal),
                result_excerpt=literal)
    finally:
        service.close()
        store.db.close()

    reopened = Store(path)
    recovered = TaskService(Settings(mode="FREE"), store=reopened)
    monkeypatch.setattr(recovered, "start", lambda: None)
    try:
        recovered._recover_goal_execution()
        recovered._recover_goal_execution()
        saved = reopened.get_goal(goal["id"])
        assert saved["current_step"] == 1 and saved["steps"][0]["state"] == "accepted"
        binding = saved["steps"][0]["result_binding"]
        assert binding["excerpt_length"] == len(literal) and binding["automatic_check_sha256"]
        assert reopened.goal_evidence_bindings(goal["id"])[0]["status"] == "current"
        assert len(reopened.jobs(10)) == 2
        assert "cited_result_excerpt" in reopened.goal_prior_evidence_context(goal["id"], 1)
        with reopened.db:
            reopened.db.execute("UPDATE jobs SET result='wrong' WHERE id=?", (first,))
        assert reopened.goal_evidence_bindings(goal["id"])[0]["status"] == "changed_or_missing"
    finally:
        recovered.close()
        reopened.db.close()


def test_short_automatic_evidence_repair_still_requires_exact_matching_result(tmp_path, monkeypatch):
    store = Store(tmp_path / "repair.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = store.create_goal("Check local result", [goal_json_check_criterion("", "0")])
        step = goal["steps"][0]
        store.configure_goal_json_check(goal["id"], 0, step["id"], step["criterion_ids"][0], "", "0")
        store.set_goal_state(goal["id"], "active")
        job = service._queue_goal_step(store.get_goal(goal["id"]))
        store.finish_job(job, "completed", result="0")
        store.advance_goal_after_completed_job(job)
        assert store.auto_verify_goal_result(goal["id"])["state"] == "completed"
        changed = " 0 "
        with store.db:
            store.db.execute("UPDATE jobs SET result=? WHERE id=?", (changed, job))
        body = {"action": "preview", "goal_id": goal["id"], "step_index": 0, "step_id": step["id"],
                "job_id": job, "result_sha256": digest(changed), "excerpt": "0",
                "evidence": "Owner reviewed the corrected exact result."}
        with pytest.raises(ValueError, match="complete"):
            goal_evidence_repair(service, body)
        body["excerpt"] = changed
        preview = goal_evidence_repair(service, body)
        result = goal_evidence_repair(service, body | {"action": "save", "confirmed": True,
                                                      "review_sha256": preview["review_sha256"]})
        assert result["continued"] is False
        assert store.goal_evidence_bindings(goal["id"])[0]["status"] == "current"
        assert len(store.jobs(10)) == 1
    finally:
        service.close()
        store.db.close()

def test_manual_evidence_cannot_use_short_excerpt_or_forge_automatic_binding(tmp_path, monkeypatch):
    store = Store(tmp_path / "manual.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = store.create_goal("Review local result", ["Review result"])
        step = goal["steps"][0]
        store.set_goal_state(goal["id"], "active")
        job = service._queue_goal_step(store.get_goal(goal["id"]))
        store.finish_job(job, "completed", result="Original result")
        store.advance_goal_after_completed_job(job)
        store.accept_goal_step(goal["id"], 0, "Owner reviewed the result.", step["criterion_ids"],
            expected_step_id=step["id"], expected_job_id=job, result_sha256=digest("Original result"),
            result_excerpt="Original result")
        with store.db:
            store.db.execute("UPDATE jobs SET result='0' WHERE id=?", (job,))
        body = {"action": "preview", "goal_id": goal["id"], "step_index": 0, "step_id": step["id"],
                "job_id": job, "result_sha256": digest("0"), "excerpt": "0",
                "evidence": "Owner reviewed the corrected result."}
        with pytest.raises(ValueError, match="complete automatically checked"):
            goal_evidence_repair(service, body)
        saved = store.get_goal(goal["id"])
        binding = saved["steps"][0]["result_binding"]
        binding.update(result_sha256=digest("0"), excerpt_sha256=digest("0"), excerpt_length=1, excerpt_start=0)
        with store.db:
            store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(saved["steps"]), goal["id"]))
        assert store.goal_evidence_bindings(goal["id"])[0]["status"] == "changed_or_missing"
        binding["automatic_check_sha256"] = "a" * 64
        with store.db:
            store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(saved["steps"]), goal["id"]))
        assert store.goal_evidence_bindings(goal["id"])[0]["status"] == "changed_or_missing"
    finally:
        service.close()
        store.db.close()
