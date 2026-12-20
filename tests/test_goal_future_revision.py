import pytest
import json
import threading
import urllib.error
import urllib.request

from omnix.desktop_server import DesktopServer, Handler
from omnix.goal_dependency_add import goal_dependency_add
from omnix.goal_result_check import goal_json_check_criterion
from omnix.store import Store


def test_future_revision_is_paused_exact_review_and_survives_restart(tmp_path):
    path = tmp_path / "future-revision.sqlite"
    store = Store(path)
    try:
        original = goal_json_check_criterion("/status", '"ready"')
        goal = store.create_goal("Review a local fixture", ["Inspect input", "Check output", original])
        ids = [step["id"] for step in goal["steps"]]
        store.set_goal_state(goal["id"], "active")
        criterion, note = "Summarise the verified fixture output", "The summary should include the verified output."
        with pytest.raises(ValueError, match="pause"):
            store.goal_future_revision_review(goal["id"], 2, ids[2], criterion, note)
        with pytest.raises(ValueError, match="pause"):
            store.replan_goal_step(goal["id"], 2, ids[2], None, criterion)
        store.set_goal_state(goal["id"], "paused")
        store.configure_goal_json_check(goal["id"], 2, ids[2], goal["steps"][2]["criterion_ids"][0],
                                        "/status", '"ready"')
        before = store.get_goal(goal["id"])
        review = store.goal_future_revision_review(goal["id"], 2, ids[2], criterion, note)
        assert review["clears_automatic_check"] is True
        assert review["previous_criterion"] == original
        assert store.get_goal(goal["id"])["steps"] == before["steps"]
        link = {"action": "preview", "source_step_id": ids[0], "target_step_id": ids[2],
                "reason": "The summary needs the inspected input evidence."}
        link_review = goal_dependency_add(store, goal["id"], link)["review"]
        goal_dependency_add(store, goal["id"], {**link, "action": "save", "confirmed": True,
                                               "review_sha256": link_review["review_sha256"]})
        with pytest.raises(ValueError, match="plan changed"):
            store.replan_goal_step(goal["id"], 2, ids[2], None, criterion,
                                   review_sha256=review["review_sha256"], owner_note=note)
        fresh = store.goal_future_revision_review(goal["id"], 2, ids[2], criterion, note)
        assert fresh["dependencies"] == [ids[0]]
        with pytest.raises(ValueError, match="plan changed"):
            store.replan_goal_step(goal["id"], 2, ids[2], None, criterion + " again",
                                   review_sha256=fresh["review_sha256"], owner_note=note)
        saved = store.replan_goal_step(goal["id"], 2, ids[2], None, criterion,
                                       review_sha256=fresh["review_sha256"], owner_note=note)
        assert saved["state"] == "paused" and saved["current_step"] == 0
        assert saved["request_budget"] == before["request_budget"]
        assert saved["token_budget"] == before["token_budget"]
        assert saved["steps"][2]["depends_on"] == [ids[0]]
        assert "automatic_json_check" not in saved["steps"][2]
        assert saved["steps"][2]["future_revision_history"][0]["previous_step_id"] == ids[2]
        assert store.jobs(10) == []
    finally:
        store.db.close()
    reopened = Store(path)
    try:
        retained = reopened.get_goal(goal["id"])
        assert retained["steps"][2]["future_revision_history"][0]["review_sha256"] == fresh["review_sha256"]
        assert retained["state"] == "paused" and reopened.jobs(10) == []
    finally:
        reopened.db.close()


@pytest.mark.parametrize("criterion,note", [
    ("Check output", "Reason for this revision is clear."),
    ("api_key=synthetic-secret", "Reason for this revision is clear."),
    ("Check new output", "password=synthetic-secret in this note"),
    ("Check new output", "short"),
])
def test_future_revision_rejects_unsafe_or_duplicate_input(tmp_path, criterion, note):
    store = Store(tmp_path / "invalid.sqlite")
    try:
        goal = store.create_goal("Local fixture", ["Inspect input", "Check output"])
        store.set_goal_state(goal["id"], "active")
        store.set_goal_state(goal["id"], "paused")
        with pytest.raises(ValueError):
            store.goal_future_revision_review(goal["id"], 1, goal["steps"][1]["id"], criterion, note)
        with pytest.raises(ValueError, match="preview and confirm"):
            store.replan_goal_step(goal["id"], 1, goal["steps"][1]["id"], None, "Another check")
        assert store.jobs(10) == []
    finally:
        store.db.close()


def test_future_revision_api_requires_exact_review_fields(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "future-review-fixture")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    headers = {"Authorization": "Bearer future-review-fixture", "Origin": "tauri://localhost",
               "Content-Type": "application/json"}
    try:
        goal = server.tasks.create_goal("Local fixture", ["Inspect input", "Check output"])
        server.tasks.store.set_goal_state(goal["id"], "active")
        server.tasks.store.set_goal_state(goal["id"], "paused")
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}"
        body = {"action": "preview_future_revision", "step_index": 1, "expected_step_id": goal["steps"][1]["id"],
                "revised_criterion": "Check the verified output", "owner_note": "Use the verified fixture output."}

        def post(payload):
            request = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
            with urllib.request.urlopen(request, timeout=3) as response:
                return json.loads(response.read())

        with pytest.raises(urllib.error.HTTPError) as denied:
            post({**body, "unexpected": True})
        assert denied.value.code == 400
        review = post(body)["review"]
        saved = post({**body, "action": "save_future_revision", "proposal_sha256": review["review_sha256"]})
        assert saved["goal"]["state"] == "paused" and saved["task_id"] is None and not saved["continued"]
        assert server.tasks.store.jobs(10) == []
    finally:
        server.shutdown()
        thread.join(timeout=3)
        server.server_close()
