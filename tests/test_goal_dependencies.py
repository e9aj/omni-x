import json

import pytest

from omnix.store import Store


def test_reviewed_prerequisite_survives_reordering_replan_and_restart(tmp_path):
    path = tmp_path / "dependencies.sqlite"
    store = Store(path)
    try:
        goal = store.create_goal("Review a local publication", ["Inspect draft", "Review style", "Publish summary"])
        store.set_goal_state(goal["id"], "active")
        store.set_goal_state(goal["id"], "paused")
        ids = [step["id"] for step in goal["steps"]]
        edited = store.insert_goal_prerequisite(goal["id"], 0, ids, ids[2], "Check source attribution")
        prerequisite = edited["steps"][2]["id"]
        assert edited["steps"][3]["depends_on"] == [prerequisite]
        order = [step["id"] for step in edited["steps"]]
        with pytest.raises(ValueError, match="dependency after"):
            store.reorder_goal_future(goal["id"], 0, order, [ids[1], ids[2], prerequisite])
        reordered = store.reorder_goal_future(goal["id"], 0, order, [prerequisite, ids[1], ids[2]])
        assert reordered["state"] == "paused"
        revised = store.replan_goal_step(goal["id"], 1, prerequisite, None, "Check source attribution and dates")
        revised_id = revised["steps"][1]["id"]
        assert revised_id != prerequisite
        assert revised["steps"][3]["depends_on"] == [revised_id]
        assert revised["request_budget"] == goal["request_budget"]
        assert revised["token_budget"] == goal["token_budget"]
        assert store.jobs(10) == []
    finally:
        store.db.close()
    reopened = Store(path)
    try:
        saved = reopened.get_goal(goal["id"])
        assert saved["steps"][3]["depends_on"] == [revised_id]
        assert saved["state"] == "paused"
        assert reopened.jobs(10) == []
    finally:
        reopened.db.close()


@pytest.mark.parametrize("dependencies", [["missing"], ["SELF"], [None], "invalid", ["duplicate", "duplicate"]])
def test_corrupt_dependency_cannot_dispatch(tmp_path, dependencies):
    store = Store(tmp_path / "invalid-dependency.sqlite")
    try:
        goal = store.create_goal("Local check", ["Inspect", "Review"])
        store.set_goal_state(goal["id"], "active")
        steps = goal["steps"]
        if dependencies == ["SELF"]:
            dependencies = [steps[0]["id"]]
        steps[0]["depends_on"] = dependencies
        with store.db:
            store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
        with pytest.raises(ValueError, match="dependency checkpoint"):
            store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.jobs(10) == []
    finally:
        store.db.close()
