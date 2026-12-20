import json

import pytest

from omnix.config import Settings
from omnix.goal_recovery_inspection import goal_recovery_inspection
from omnix.goal_tree_settlement import goal_tree_review
from omnix.store import Store
from omnix.task_service import TaskService


def test_failed_specialists_can_be_inspected_without_changing_goal(tmp_path, monkeypatch):
    store = Store(tmp_path / "specialists.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = store.create_goal("Review local output", ["Review evidence", "Review final result"])
        step = goal["steps"][0]
        store.set_goal_state(goal["id"], "active")
        root = service._queue_goal_step(store.get_goal(goal["id"]))
        assert store.claim_job(root)
        child = store.create_job("Synthetic specialist " + "😀" * 4000, parent_job_id=root, policy={})
        secret = store.create_job("password=synthetic-secret", parent_job_id=root, policy={})
        assert store.finish_job(child, "failed", error="Synthetic failure")
        assert store.finish_job(secret, "cancelled")
        assert store.finish_job(root, "completed", result="Root result")
        store.advance_goal_after_completed_job(root)
        tree = goal_tree_review(store, goal["id"], step["id"], root)
        assert tree["status"] == "failed"
        base = {"kind": "milestone_tree", "goal_id": goal["id"], "step_id": step["id"],
                "job_id": root, "proposal_sha256": tree["review_sha256"]}
        before = store.get_goal(goal["id"])
        listing = goal_recovery_inspection(service, dict(base, action="list"))
        tasks = {task["id"]: task for task in listing["tasks"]}
        assert tasks[secret]["fields"]["prompt"] == "withheld"
        assert tasks[child]["fields"]["error"] == "available"
        assert "synthetic-secret" not in json.dumps(listing)
        page_request = dict(base, action="page", inspection_sha256=listing["inspection_sha256"],
                            task_id=child, field="prompt", offset=0)
        page = goal_recovery_inspection(service, page_request)
        assert len(page["text"]) == 4000 and page["next_offset"] == 4000
        next_page = goal_recovery_inspection(service, dict(page_request, offset=4000))
        assert next_page["next_offset"] is None and next_page["text"].endswith("😀")
        with pytest.raises(ValueError):
            goal_recovery_inspection(service, dict(page_request, task_id=secret))
        with pytest.raises(ValueError):
            goal_recovery_inspection(service, dict(page_request, task_id=root))
        with pytest.raises(ValueError):
            goal_recovery_inspection(service, dict(page_request, offset=1))
        with pytest.raises(ValueError):
            goal_recovery_inspection(service, dict(page_request, step_id="0" * 36))
        # A prompt change must invalidate the inspection even though the
        # specialist tree digest covers policy/result/error rather than prompt.
        with store.db:
            store.db.execute("UPDATE jobs SET prompt=? WHERE id=?", ("Changed prompt", child))
        with pytest.raises(ValueError, match="changed"):
            goal_recovery_inspection(service, page_request)
        assert store.get_goal(goal["id"]) == before
        assert len(store.jobs()) == 3
        with store.db:
            store.db.execute("UPDATE jobs SET error=? WHERE id=?", ("Changed failure", child))
        with pytest.raises(ValueError, match="changed"):
            goal_recovery_inspection(service, dict(base, action="list"))
    finally:
        service.close()
        store.db.close()
