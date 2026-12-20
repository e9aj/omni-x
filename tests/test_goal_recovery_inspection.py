"""Synthetic, local-only checks for exact Goal recovery inspection."""
import json

import pytest

from omnix.config import Settings
from omnix.goal_recovery_inspection import goal_recovery_inspection
from omnix.store import Store
from omnix.task_service import TaskService


def fixture(tmp_path):
    store = Store(tmp_path / "inspection.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    goal = store.create_goal("Review fixture", ["Verify local output"])
    store.set_goal_state(goal["id"], "active")
    job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(job)
    assert store.finish_running_job(job, "failed", error="Synthetic failure")
    child = store.create_job("Synthetic specialist prompt", parent_job_id=job)
    with store.db:
        store.db.execute("UPDATE jobs SET state='completed',result=?,finished=2 WHERE id=?",
                         ("Synthetic result " + "😀" * 4100, child))
    proposal = store.goal_recovery_proposal(goal["id"], 0)
    return store, service, goal["id"], job, child, proposal["proposal_sha256"]


def test_inspection_paginates_only_exact_settled_goal_tree(tmp_path):
    store, service, goal, root, child, proposal = fixture(tmp_path)
    try:
        base = {"goal_id": goal, "proposal_sha256": proposal}
        before = store.get_goal(goal)
        listing = goal_recovery_inspection(service, {"action": "list", **base})
        assert {item["id"] for item in listing["tasks"]} == {root, child}
        assert "Synthetic specialist prompt" not in json.dumps(listing)
        request = {"action": "page", **base, "inspection_sha256": listing["inspection_sha256"],
                   "task_id": child, "field": "result", "offset": 0}
        first = goal_recovery_inspection(service, request)
        assert first["next_offset"] == 4000 and len(first["text"]) == 4000
        second = goal_recovery_inspection(service, {**request, "offset": 4000})
        assert second["next_offset"] is None and first["text"] + second["text"] == "Synthetic result " + "😀" * 4100
        for invalid in ({"task_id": "f" * 36}, {"field": "policy_json"}, {"offset": 1},
                        {"inspection_sha256": "0" * 64}, {"proposal_sha256": "0" * 64}):
            with pytest.raises(ValueError):
                goal_recovery_inspection(service, {**request, **invalid})
        assert store.get_goal(goal) == before
        assert len(store.jobs(20)) == 2
    finally:
        service.close()
        store.db.close()


def test_withholds_credentials_and_rejects_changed_or_live_inspection(tmp_path):
    store, service, goal, root, child, proposal = fixture(tmp_path)
    try:
        base = {"goal_id": goal, "proposal_sha256": proposal}
        with store.db:
            store.db.execute("UPDATE jobs SET prompt=? WHERE id=?", ("password=synthetic-fixture", child))
        listing = goal_recovery_inspection(service, {"action": "list", **base})
        task = next(item for item in listing["tasks"] if item["id"] == child)
        assert task["fields"]["prompt"] == "withheld"
        page = {"action": "page", **base, "inspection_sha256": listing["inspection_sha256"],
                "task_id": child, "field": "prompt", "offset": 0}
        with pytest.raises(ValueError, match="unavailable"):
            goal_recovery_inspection(service, page)
        with store.db:
            store.db.execute("UPDATE jobs SET prompt=? WHERE id=?", ("Changed synthetic prompt", child))
        with pytest.raises(ValueError, match="changed"):
            goal_recovery_inspection(service, {**page, "field": "result"})
        with service._inflight_lock:
            service._inflight.add(child)
        try:
            with pytest.raises(ValueError, match="settle"):
                goal_recovery_inspection(service, {"action": "list", **base})
        finally:
            with service._inflight_lock:
                service._inflight.discard(child)
        with store.db:
            store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("Changed result", child))
        with pytest.raises(ValueError, match="checkpoint changed"):
            goal_recovery_inspection(service, {"action": "list", **base})
    finally:
        service.close()
        store.db.close()
