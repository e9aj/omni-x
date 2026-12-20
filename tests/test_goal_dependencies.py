import json
import threading
import urllib.error
import urllib.request

import pytest

from omnix.store import Store
from omnix.desktop_server import DesktopServer, Handler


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
        criterion = "Check source attribution and dates"
        note = "Include the date of each source in the review."
        review = store.goal_future_revision_review(goal["id"], 1, prerequisite, criterion, note)
        revised = store.replan_goal_step(goal["id"], 1, prerequisite, None, criterion,
                                         review_sha256=review["review_sha256"], owner_note=note)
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


def test_reviewed_removal_allows_reorder_without_removing_work(tmp_path):
    store = Store(tmp_path / "remove-dependency.sqlite")
    try:
        goal = store.create_goal("Review local publication", ["Inspect", "Review", "Publish"])
        store.set_goal_state(goal["id"], "active")
        store.set_goal_state(goal["id"], "paused")
        ids = [step["id"] for step in goal["steps"]]
        added = store.insert_goal_prerequisite(goal["id"], 0, ids, ids[2], "Check attribution")
        order = [step["id"] for step in added["steps"]]
        dependency = order[2]
        with pytest.raises(ValueError, match="checkpoint changed"):
            store.remove_goal_dependency(goal["id"], 1, order, ids[2], [dependency], dependency)
        with pytest.raises(ValueError, match="dependency changed"):
            store.remove_goal_dependency(goal["id"], 0, order, ids[2], [ids[1]], dependency)
        removed = store.remove_goal_dependency(goal["id"], 0, order, ids[2], [dependency], dependency)
        assert [step["id"] for step in removed["steps"]] == order
        assert removed["steps"][3]["depends_on"] == []
        assert removed["acceptance_criteria"] == added["acceptance_criteria"]
        assert removed["request_budget"] == added["request_budget"]
        assert removed["token_budget"] == added["token_budget"]
        assert removed["state"] == "paused" and not store.jobs(10)
        with pytest.raises(ValueError, match="dependency changed"):
            store.remove_goal_dependency(goal["id"], 0, order, ids[2], [dependency], dependency)
        reordered = store.reorder_goal_future(goal["id"], 0, order, [ids[2], dependency, ids[1]])
        assert [step["id"] for step in reordered["steps"]][1:] == [ids[2], dependency, ids[1]]
    finally:
        store.db.close()


def test_dependency_removal_rejects_active_current_and_executed_targets(tmp_path):
    store = Store(tmp_path / "dependency-boundary.sqlite")
    try:
        goal = store.create_goal("Local review", ["Current", "Future"])
        store.set_goal_state(goal["id"], "active")
        ids = [step["id"] for step in goal["steps"]]
        with pytest.raises(ValueError, match="pause"):
            store.remove_goal_dependency(goal["id"], 0, ids, ids[1], [ids[0]], ids[0])
        store.set_goal_state(goal["id"], "paused")
        with pytest.raises(ValueError, match="untouched future"):
            store.remove_goal_dependency(goal["id"], 0, ids, ids[0], [ids[0]], ids[0])
        row = store.db.execute("SELECT steps_json FROM goals WHERE id=?", (goal["id"],)).fetchone()
        steps = json.loads(row["steps_json"])
        steps[1].update({"depends_on": [ids[0]], "attempts": 1})
        with store.db:
            store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
        with pytest.raises(ValueError, match="untouched future"):
            store.remove_goal_dependency(goal["id"], 0, ids, ids[1], [ids[0]], ids[0])
        assert not store.jobs(10)
    finally:
        store.db.close()


def test_dependency_removal_api_requires_auth_and_exact_fields(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "dependency-review-fixture-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        store = server.tasks.store
        goal = store.create_goal("Local review", ["Current", "Future"])
        store.set_goal_state(goal["id"], "active")
        store.set_goal_state(goal["id"], "paused")
        ids = [step["id"] for step in goal["steps"]]
        added = store.insert_goal_prerequisite(goal["id"], 0, ids, ids[1], "Check evidence")
        order = [step["id"] for step in added["steps"]]
        payload = {"action": "remove_dependency", "expected_current_step": 0, "expected_step_ids": order,
                   "before_step_id": ids[1], "expected_dependencies": [order[1]], "dependency_id": order[1]}
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}"
        headers = {"Authorization": "Bearer dependency-review-fixture-token", "Origin": "tauri://localhost",
                   "Content-Type": "application/json"}
        def post(data, request_headers):
            return urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(data).encode(),
                                                                  headers=request_headers, method="POST"), timeout=2)
        with pytest.raises(urllib.error.HTTPError) as denied:
            post(payload, {})
        assert denied.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as invalid:
            post({**payload, "extra": True}, headers)
        assert invalid.value.code == 400
        with post(payload, headers) as response:
            result = json.loads(response.read())
        assert result["task_id"] is None and result["continued"] is False
        assert result["goal"]["steps"][2]["depends_on"] == []
        assert not store.jobs(10)
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()
