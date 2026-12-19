"""Reviewed future-plan removal and restoration preserve work and constraints."""
import json

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


REASON = "The owner confirmed this future deliverable is no longer needed."


def remove(store, goal, index):
    return store.remove_goal_future_milestone(goal["id"], goal["current_step"],
        [step["id"] for step in goal["steps"]], goal["steps"][index]["id"], REASON)


def restore(store, goal, target):
    return store.restore_goal_future_milestone(goal["id"], goal["current_step"],
        [step["id"] for step in goal["steps"]], target)


def test_archiving_and_restoring_preserves_history_and_does_not_dispatch(tmp_path):
    path = tmp_path / "future.sqlite"
    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store)
    try:
        goal = store.create_goal("Review local outputs", ["First result", "Obsolete result", "Final result"])
        goal = store.set_goal_state(goal["id"], "paused")
        original = goal["steps"][1]
        result = service.goal_action(goal["id"], "remove_future", expected_current_step=0,
            expected_step_ids=[s["id"] for s in goal["steps"]], target_step_id=original["id"], owner_note=REASON)
        assert result["task_id"] is None and not result["continued"]
        goal = result["goal"]
        archive = goal["steps"][0]["removed_milestones"]
        assert archive[0]["step"]["id"] == original["id"] and archive[0]["reason"] == REASON
        assert len(goal["steps"]) == len(goal["acceptance_criteria"]) == 2
        assert store.jobs(10) == []
        assert goal["request_budget"]["used"] == 0 and goal["token_budget"]["reserved"] == 0
    finally:
        service.close(); store.db.close()
    store = Store(path)
    try:
        goal = store.get_goal(goal["id"])
        restored = restore(store, goal, original["id"])
        assert restored["steps"][-1]["id"] == original["id"]
        assert restored["steps"][0]["removed_milestones"][0]["restored_at"]
        assert restored["steps"][-1]["criterion_ids"] == original["criterion_ids"]
        assert store.jobs(10) == []
        with pytest.raises(ValueError, match="unavailable"):
            restore(store, restored, original["id"])
    finally:
        store.db.close()


def test_removal_rejects_stale_current_referenced_and_active_plans(tmp_path):
    store = Store(tmp_path / "guards.sqlite")
    try:
        goal = store.create_goal("Review local outputs", ["First result", "Prerequisite", "Dependent"])
        with pytest.raises(ValueError, match="pause"):
            remove(store, goal, 1)
        goal = store.set_goal_state(goal["id"], "paused")
        steps = goal["steps"]
        steps[2]["depends_on"] = [steps[1]["id"]]
        with store.db:
            store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
        with pytest.raises(ValueError, match="dependency"):
            remove(store, goal, 1)
        with pytest.raises(ValueError, match="untouched future"):
            remove(store, goal, 0)
        with pytest.raises(ValueError, match="checkpoint changed"):
            store.remove_goal_future_milestone(goal["id"], 1, [s["id"] for s in steps], steps[2]["id"], REASON)
        with pytest.raises(ValueError, match="invalid"):
            store.remove_goal_future_milestone(goal["id"], 0, [s["id"] for s in steps], steps[2]["id"], "password=synthetic-secret")
        assert len(store.get_goal(goal["id"])["steps"]) == 3
    finally:
        store.db.close()


def test_restore_rejects_missing_original_dependency(tmp_path):
    store = Store(tmp_path / "dependencies.sqlite")
    try:
        goal = store.create_goal("Review local outputs", ["Current", "Prerequisite", "Dependent"])
        goal = store.set_goal_state(goal["id"], "paused")
        steps = goal["steps"]
        steps[2]["depends_on"] = [steps[1]["id"]]
        with store.db:
            store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
        goal = remove(store, goal, 2)
        goal = remove(store, goal, 1)
        with pytest.raises(ValueError, match="dependencies"):
            restore(store, goal, steps[2]["id"])
        assert len(store.get_goal(goal["id"])["steps"]) == 1
        goal = restore(store, goal, steps[1]["id"])
        goal = restore(store, goal, steps[2]["id"])
        assert goal["steps"][-1]["depends_on"] == [steps[1]["id"]]
    finally:
        store.db.close()


def test_archive_survives_inserting_before_first_milestone(tmp_path):
    store = Store(tmp_path / "insert.sqlite")
    try:
        goal = store.create_goal("Review local outputs", ["Current", "Obsolete"])
        goal = store.set_goal_state(goal["id"], "paused")
        archived_id = goal["steps"][1]["id"]
        goal = remove(store, goal, 1)
        goal = store.insert_goal_prerequisite(goal["id"], 0, [s["id"] for s in goal["steps"]],
                                             goal["steps"][0]["id"], "Check the local input first")
        assert goal["steps"][0]["removed_milestones"][0]["step"]["id"] == archived_id
        assert restore(store, goal, archived_id)["steps"][-1]["id"] == archived_id
    finally:
        store.db.close()
