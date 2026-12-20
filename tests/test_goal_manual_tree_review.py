"""Manual Goal acceptance must honour the exact bounded specialist tree."""
import hashlib
import json

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


@pytest.fixture
def completed_goal(tmp_path, monkeypatch):
    store = Store(tmp_path / "manual-tree.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store, workspace=tmp_path)
    monkeypatch.setattr(service, "start", lambda: None)
    goal = store.create_goal("Review local deliverables", ["Review the first result", "Review the final result"],
                             request_limit=5, token_limit=5000)
    store.set_goal_state(goal["id"], "active")
    root = service._queue_goal_step(store.get_goal(goal["id"]))
    assert store.finish_job(root, "completed", result="Synthetic root result for review.")
    current = store.advance_goal_after_completed_job(root)
    step = current["steps"][0]
    binding = {"expected_step_id": step["id"], "expected_job_id": root,
               "result_sha256": hashlib.sha256(b"Synthetic root result for review.").hexdigest(),
               "result_excerpt": "Synthetic root result for review."}
    yield store, service, goal["id"], step, root, binding
    service.close()
    store.db.close()


@pytest.mark.parametrize("state", ["failed", "cancelled"])
def test_failed_specialist_blocks_manual_acceptance_and_can_be_replanned(completed_goal, state):
    store, service, goal_id, step, root, binding = completed_goal
    child = store.create_job("Private synthetic specialist prompt", parent_job_id=root, policy={})
    assert store.finish_job(child, state, error="Private synthetic error")
    page = store.goal_result_review_page(goal_id, step["id"], root)
    assert page["tree"]["status"] == "failed"
    assert any(t["id"] == child and t["state"] == state for t in page["tree"]["tasks"])
    assert "Private synthetic" not in json.dumps(page["tree"])
    with pytest.raises(ValueError, match="exact owner review"):
        store.accept_goal_step(goal_id, 0, "Owner reviewed the root result.", step["criterion_ids"], **binding)
    assert store.get_goal(goal_id)["current_step"] == 0 and len(store.jobs(10)) == 2
    service.goal_action(goal_id, "reject", step_index=0, expected_step_id=step["id"],
                        expected_job_id=root, rejection_reason="The specialist task did not complete.")
    revised = service.goal_action(goal_id, "replan", step_index=0, expected_step_id=step["id"],
                                  expected_job_id=root, revised_criterion="Review the missing specialist evidence.")
    assert revised["goal"]["state"] == "paused" and len(store.jobs(10)) == 2
    assert revised["goal"]["steps"][0]["prior_job_ids"] == [root]
    assert revised["goal"]["request_budget"]["limit_count"] == 5
    resumed = service.goal_action(goal_id, "resume")
    assert resumed["continued"] and len(store.jobs(10)) == 3


def test_accept_rechecks_tree_after_review_and_waits_for_active_children(completed_goal):
    store, _, goal_id, step, root, binding = completed_goal
    assert store.goal_result_review_page(goal_id, step["id"], root)["tree"]["status"] == "settled"
    child = store.create_job("Synthetic specialist", parent_job_id=root, policy={})
    assert store.goal_result_review_page(goal_id, step["id"], root)["tree"]["status"] == "pending"
    with pytest.raises(ValueError, match="must settle"):
        store.accept_goal_step(goal_id, 0, "Owner reviewed the root result.", step["criterion_ids"], **binding)
    assert store.finish_job(child, "completed", result="Synthetic specialist result")
    saved = store.accept_goal_step(goal_id, 0, "Owner reviewed the root result.", step["criterion_ids"], **binding)
    assert saved["steps"][0]["state"] == "accepted" and saved["current_step"] == 1


def test_oversized_or_unowned_tree_cannot_be_accepted(completed_goal):
    store, _, goal_id, step, root, binding = completed_goal
    for _ in range(128):
        child = store.create_job("Synthetic", parent_job_id=root, policy={})
        assert store.finish_job(child, "completed", result="Synthetic")
    assert store.goal_result_review_page(goal_id, step["id"], root)["tree"] == {"status": "unavailable", "tasks": [], "review_sha256": None}
    with pytest.raises(ValueError, match="unavailable"):
        store.accept_goal_step(goal_id, 0, "Owner reviewed the root result.", step["criterion_ids"], **binding)
    with store.db:
        store.db.execute("UPDATE jobs SET policy_json=? WHERE id=?", ('{"goal_id":"other"}', root))
    assert store.goal_result_review_page(goal_id, step["id"], root)["tree"]["status"] == "unavailable"


def test_failed_tree_acknowledgement_is_exact_and_later_changes_invalidate_evidence(completed_goal):
    store, service, goal_id, step, root, binding = completed_goal
    child = store.create_job("Synthetic child", parent_job_id=root, policy={})
    assert store.finish_job(child, "cancelled", error="Synthetic cancellation")
    store.stop_goal(goal_id, "paused")
    tree = store.goal_result_review_page(goal_id, step["id"], root)["tree"]
    assert tree["status"] == "failed"
    with store.db:
        store.db.execute("UPDATE jobs SET error=? WHERE id=?", ("Changed synthetic cancellation", child))
    with pytest.raises(ValueError, match="exact owner review"):
        service.goal_action(goal_id, "accept_reviewed_tree", "Owner checked the result.", step["criterion_ids"],
                            step_index=0, proposal_sha256=tree["review_sha256"], **binding)
    tree = store.goal_result_review_page(goal_id, step["id"], root)["tree"]
    result = service.goal_action(goal_id, "accept_reviewed_tree", "Owner checked the incomplete specialist.",
                                 step["criterion_ids"], step_index=0, proposal_sha256=tree["review_sha256"], **binding)
    assert result["goal"]["steps"][0]["result_binding"]["owner_reviewed_incomplete_specialists"] is True
    assert store.goal_evidence_bindings(goal_id)[0]["status"] == "current"
    with store.db:
        store.db.execute("UPDATE jobs SET error=? WHERE id=?", ("Another change", child))
    assert store.goal_evidence_bindings(goal_id)[0]["status"] == "changed_or_missing"
    with pytest.raises(ValueError, match="earlier owner evidence"):
        store.goal_prior_evidence_context(goal_id, 1)


def test_tree_only_change_requires_fresh_owner_evidence_review(completed_goal):
    from omnix.goal_evidence_repair import goal_evidence_repair
    store, service, goal_id, step, root, binding = completed_goal
    store.stop_goal(goal_id, "paused")
    store.accept_goal_step(goal_id, 0, "Owner reviewed the original result.", step["criterion_ids"], **binding)
    child = store.create_job("Synthetic specialist", parent_job_id=root, policy={})
    assert store.finish_job(child, "completed", result="Synthetic specialist evidence")
    assert store.goal_evidence_bindings(goal_id)[0]["status"] == "changed_or_missing"
    body = {"action": "preview", "goal_id": goal_id, "step_index": 0, "step_id": step["id"], "job_id": root,
            "result_sha256": binding["result_sha256"], "excerpt": binding["result_excerpt"],
            "evidence": "Owner reviewed the newly completed specialist and the root result."}
    preview = goal_evidence_repair(service, body)
    saved = goal_evidence_repair(service, body | {"action": "save", "confirmed": True,
                                                 "review_sha256": preview["review_sha256"]})
    assert saved["continued"] is False and store.goal_evidence_bindings(goal_id)[0]["status"] == "current"
    assert len(store.jobs(10)) == 2


def test_older_result_binding_without_tree_requires_review(completed_goal):
    from omnix.goal_evidence_repair import goal_evidence_repair
    store, service, goal_id, step, root, binding = completed_goal
    store.stop_goal(goal_id, "paused")
    store.accept_goal_step(goal_id, 0, "Owner reviewed the original result.", step["criterion_ids"], **binding)
    with store.db:
        steps = json.loads(store.db.execute("SELECT steps_json FROM goals WHERE id=?", (goal_id,)).fetchone()[0])
        del steps[0]["result_binding"]["specialist_tree_sha256"]
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal_id))
    assert store.goal_evidence_bindings(goal_id)[0]["status"] == "changed_or_missing"
    body = {"action": "preview", "goal_id": goal_id, "step_index": 0, "step_id": step["id"], "job_id": root,
            "result_sha256": binding["result_sha256"], "excerpt": binding["result_excerpt"],
            "evidence": "Owner reviewed the legacy result and its specialist tree."}
    preview = goal_evidence_repair(service, body)
    goal_evidence_repair(service, body | {"action": "save", "confirmed": True, "review_sha256": preview["review_sha256"]})
    assert store.goal_evidence_bindings(goal_id)[0]["status"] == "current"
