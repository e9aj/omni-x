"""Reviewed draft starts use only temporary local goals and synthetic policy."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from omnix.config import Settings
from omnix.goal_dispatch_window import goal_dispatch_window_request
from omnix.store import Store
from omnix.task_service import TaskService


@pytest.fixture
def draft(tmp_path, monkeypatch):
    store = Store(tmp_path / "start.sqlite3")
    settings = [Settings(mode="FREE")]
    service = TaskService(settings[0], store=store, workspace=tmp_path, settings_provider=lambda: settings[0])
    monkeypatch.setattr(service, "start", lambda: None)
    goal = store.create_goal("Review local evidence", ["Inspect evidence", "Summarise evidence"],
                             request_limit=3, token_limit=1000)
    try:
        yield store, service, goal["id"], settings
    finally:
        service.close()
        store.db.close()


def preview(service, goal_id):
    return service.goal_action(goal_id, "preview_start")["review"]


def start(service, goal_id, review):
    return service.goal_action(goal_id, "reviewed_start", proposal_sha256=review["review_sha256"])


def set_window(store, goal_id):
    body = {"action": "preview", "goal_id": goal_id, "seconds": 120}
    review = goal_dispatch_window_request(store, body)
    goal_dispatch_window_request(store, body | {"action": "save", "confirmed": True,
                                                "review_sha256": review["review_sha256"]})


def test_draft_review_is_read_only_and_concurrent_start_queues_once(draft):
    store, service, goal_id, _ = draft
    set_window(store, goal_id)
    before = store.get_goal(goal_id)
    review = preview(service, goal_id)
    assert review["operation"] == "start" and review["dispatch_window_seconds"] == 120
    assert review["dispatch_expires_at"] is None and store.get_goal(goal_id) == before
    assert not store.jobs(10)
    with pytest.raises(ValueError):
        service.goal_action(goal_id, "preview_resume")
    with pytest.raises(ValueError):
        service.goal_action(goal_id, "reviewed_start", proposal_sha256="bad")

    def attempt(_):
        try:
            return start(service, goal_id, review)["task_id"]
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, range(2)))
    assert sum(item is not None for item in results) == 1
    assert len(store.jobs(10)) == 1
    saved = store.get_goal(goal_id)
    assert saved["state"] == "active" and saved["steps"][0]["dispatch_window"]["started_at"] > 0


def test_changed_plan_policy_and_allowance_invalidate_start(draft):
    store, service, goal_id, settings = draft
    review = preview(service, goal_id)
    settings[0] = replace(settings[0], tool_policy="deny" if settings[0].tool_policy != "deny" else "ask")
    with pytest.raises(ValueError, match="changed"):
        start(service, goal_id, review)
    review = preview(service, goal_id)
    assert store.reserve_inference_budget(goal_id, 100)
    with pytest.raises(ValueError, match="changed"):
        start(service, goal_id, review)
    review = preview(service, goal_id)
    with store.db:
        store.db.execute("UPDATE goals SET objective=objective || ' changed' WHERE id=?", (goal_id,))
    with pytest.raises(ValueError, match="changed"):
        start(service, goal_id, review)
    assert not store.jobs(10) and store.get_goal(goal_id)["state"] == "draft"


def test_policy_change_during_activation_restores_draft_window(draft):
    store, service, goal_id, settings = draft
    set_window(store, goal_id)
    review = preview(service, goal_id)
    original = settings[0]
    changed = replace(original, tool_policy="deny" if original.tool_policy != "deny" else "ask")
    values = iter((original, changed))
    service.settings_provider = lambda: next(values, changed)
    with pytest.raises(ValueError, match="policy changed"):
        start(service, goal_id, review)
    saved = store.get_goal(goal_id)
    assert saved["state"] == "draft" and saved["steps"][0]["dispatch_window"]["started_at"] is None
    assert not store.jobs(10)
    service.settings_provider = lambda: original
    assert start(service, goal_id, preview(service, goal_id))["continued"]


def test_exhaustion_and_non_draft_do_not_start(draft):
    store, service, goal_id, _ = draft
    assert store.reserve_inference_budget(goal_id, 1000)
    with pytest.raises(ValueError, match="allowance"):
        preview(service, goal_id)
    store.stop_goal(goal_id, "paused")
    with pytest.raises(ValueError, match="draft"):
        preview(service, goal_id)
    assert not store.jobs(10)


def test_desktop_api_requires_reviewed_start(monkeypatch, tmp_path):
    import json
    import threading
    import urllib.error
    import urllib.request

    from omnix.desktop_server import DesktopServer, Handler

    monkeypatch.setenv("OMNIX_IPC_TOKEN", "unit-test-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    monkeypatch.setattr(server.tasks, "start", lambda: None)
    goal = server.tasks.store.create_goal("Review local evidence", ["Inspect evidence"])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(body):
        headers = {"Authorization": "Bearer unit-test-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}",
                                     data=json.dumps(body).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=3) as response:
            return json.loads(response.read())

    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            request({"action": "start"})
        assert denied.value.code == 400
        review = request({"action": "preview_start"})["review"]
        assert review["operation"] == "start" and not server.tasks.store.jobs(10)
        result = request({"action": "reviewed_start", "proposal_sha256": review["review_sha256"]})
        assert result["continued"] and len(server.tasks.store.jobs(10)) == 1
        with pytest.raises(urllib.error.HTTPError):
            request({"action": "reviewed_start", "proposal_sha256": review["review_sha256"]})
        for action in ("start", "resume"):
            with pytest.raises(urllib.error.HTTPError) as denied:
                request({"action": action})
            assert denied.value.code == 400
        request({"action": "pause"})
        with pytest.raises(urllib.error.HTTPError) as denied:
            request({"action": "resume"})
        assert denied.value.code == 400
        resume = request({"action": "preview_resume"})["review"]
        assert resume["operation"] == "resume"
        assert request({"action": "reviewed_resume", "proposal_sha256": resume["review_sha256"]})["continued"]
    finally:
        server.shutdown()
        thread.join(timeout=3)
        server.server_close()
