"""Local event suggestions require consent and cannot execute work."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from omnix.desktop_server import DesktopServer, Handler
from omnix.proactive_assistance import proactive_request
from omnix.store import Store


@pytest.fixture
def store(tmp_path):
    instance = Store(tmp_path / "proactive.sqlite")
    try:
        yield instance
    finally:
        instance.db.close()


def exhaust(store):
    goal = store.create_goal("Private objective text", ["Private criterion text"], request_limit=1, token_limit=1000)
    store.set_goal_state(goal["id"], "active")
    assert store.reserve_inference_budget(goal["id"], 100)
    with pytest.raises(ValueError, match="allowance exhausted"):
        store.queue_goal_step(goal["id"], 0, {"mode": "FREE", "allow_paid": False})
    return goal["id"]


def interrupt(store):
    goal = store.create_goal("Private interrupted objective", ["Private checkpoint"],
                             request_limit=5, token_limit=4000)
    store.set_goal_state(goal["id"], "active")
    job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(job)
    step = store.get_goal(goal["id"])["steps"][0]
    store.recover_orphaned_jobs()
    store.pause_interrupted_goal_job(goal["id"], 0, step["id"], job)
    assert store.get_goal(goal["id"])["state"] == "paused"
    return goal["id"]


def test_restart_consent_is_separate_future_only_and_cannot_resume(store):
    proactive_request(store, {"action": "consent", "enabled": True})
    old_goal = interrupt(store)
    assert proactive_request(store, {"action": "list"})["suggestions"] == []
    proactive_request(store, {"action": "restart_consent", "enabled": True})
    assert proactive_request(store, {"action": "list"})["suggestions"] == []
    goal_id = interrupt(store)
    suggestion, = proactive_request(store, {"action": "list"})["suggestions"]
    assert suggestion["kind"] == "restart" and suggestion["goal_id"] == goal_id != old_goal
    assert "Private" not in suggestion["draft"]
    before, jobs = store.get_goal(goal_id), store.jobs(100)
    assert proactive_request(store, {"action": "review", "event_id": suggestion["event_id"]})["suggestion"] == suggestion
    proactive_request(store, {"action": "dismiss", "event_id": suggestion["event_id"]})
    assert proactive_request(store, {"action": "dismissed"})["suggestions"] == [suggestion]
    proactive_request(store, {"action": "restore", "event_id": suggestion["event_id"]})
    assert store.get_goal(goal_id) == before and store.jobs(100) == jobs
    proactive_request(store, {"action": "restart_consent", "enabled": False})
    assert proactive_request(store, {"action": "list"})["enabled"] is True
    with pytest.raises(ValueError, match="no longer available"):
        proactive_request(store, {"action": "review", "event_id": suggestion["event_id"]})


def test_restart_and_allowance_share_paging_but_not_consent(store):
    proactive_request(store, {"action": "restart_consent", "enabled": True})
    restart_goal = interrupt(store)
    exhaust(store)
    state = proactive_request(store, {"action": "list"})
    assert not state["enabled"] and state["restart_enabled"]
    assert [item["goal_id"] for item in state["suggestions"]] == [restart_goal]
    proactive_request(store, {"action": "consent", "enabled": True})
    exhaust(store)
    state = proactive_request(store, {"action": "list", "before": None})
    assert [item["kind"] for item in state["suggestions"]] == ["allowance", "restart"]
    store.stop_goal(restart_goal, "cancelled")
    assert [item["kind"] for item in proactive_request(store, {"action": "list"})["suggestions"]] == ["allowance"]


def test_consent_is_opt_in_future_only_and_dismissal_is_durable(store):
    exhaust(store)
    assert proactive_request(store, {"action": "list"}) == {"enabled": False, "restart_enabled": False, "rejection_enabled": False, "suggestions": []}
    assert proactive_request(store, {"action": "consent", "enabled": True}) == {"enabled": True, "restart_enabled": False, "rejection_enabled": False, "suggestions": []}
    goal_id = exhaust(store)
    state = proactive_request(store, {"action": "list"})
    suggestion, = state["suggestions"]
    assert suggestion["goal_id"] == goal_id and suggestion["milestone"] == 1
    assert "Private" not in suggestion["draft"]
    before = store.get_goal(goal_id)
    assert proactive_request(store, {"action": "review", "event_id": suggestion["event_id"]})["suggestion"] == suggestion
    assert store.get_goal(goal_id) == before and not store.jobs(10)
    assert proactive_request(store, {"action": "dismiss", "event_id": suggestion["event_id"]})["suggestions"] == []
    with pytest.raises(ValueError, match="no longer available"):
        proactive_request(store, {"action": "review", "event_id": suggestion["event_id"]})
    assert proactive_request(store, {"action": "list"})["suggestions"] == []


def test_disabling_and_changed_goal_invalidate_review(store):
    proactive_request(store, {"action": "consent", "enabled": True})
    goal_id = exhaust(store)
    event = proactive_request(store, {"action": "list"})["suggestions"][0]["event_id"]
    proactive_request(store, {"action": "consent", "enabled": False})
    with pytest.raises(ValueError):
        proactive_request(store, {"action": "review", "event_id": event})
    assert proactive_request(store, {"action": "consent", "enabled": True})["suggestions"] == []
    second = exhaust(store)
    event = proactive_request(store, {"action": "list"})["suggestions"][0]["event_id"]
    store.stop_goal(second, "cancelled")
    with pytest.raises(ValueError):
        proactive_request(store, {"action": "review", "event_id": event})
    assert store.get_goal(goal_id)["state"] == "paused"


def test_dismissed_suggestion_can_be_restored_without_resuming_work(store):
    proactive_request(store, {"action": "consent", "enabled": True})
    goal_id = exhaust(store)
    suggestion, = proactive_request(store, {"action": "list"})["suggestions"]
    event = suggestion["event_id"]
    before = store.get_goal(goal_id)
    with pytest.raises(ValueError, match="no longer available"):
        proactive_request(store, {"action": "restore", "event_id": event})
    proactive_request(store, {"action": "dismiss", "event_id": event})
    assert proactive_request(store, {"action": "dismissed"})["suggestions"] == [suggestion]
    assert proactive_request(store, {"action": "restore", "event_id": event})["suggestions"] == [suggestion]
    assert proactive_request(store, {"action": "dismissed"})["suggestions"] == []
    proactive_request(store, {"action": "dismiss", "event_id": event})
    proactive_request(store, {"action": "consent", "enabled": False})
    proactive_request(store, {"action": "consent", "enabled": True})
    with pytest.raises(ValueError, match="no longer available"):
        proactive_request(store, {"action": "restore", "event_id": event})
    assert store.get_goal(goal_id) == before and not store.jobs(10)


def test_stale_dismissed_suggestion_cannot_be_restored(store):
    proactive_request(store, {"action": "consent", "enabled": True})
    goal_id = exhaust(store)
    event = proactive_request(store, {"action": "list"})["suggestions"][0]["event_id"]
    proactive_request(store, {"action": "dismiss", "event_id": event})
    store.stop_goal(goal_id, "cancelled")
    assert proactive_request(store, {"action": "dismissed"})["suggestions"] == []
    with pytest.raises(ValueError, match="no longer available"):
        proactive_request(store, {"action": "restore", "event_id": event})


def test_dismissed_pagination_reaches_older_events_and_validates_cursor(store):
    proactive_request(store, {"action": "consent", "enabled": True})
    events = []
    for _ in range(23):
        exhaust(store)
        event = proactive_request(store, {"action": "list"})["suggestions"][0]["event_id"]
        events.append(event)
        proactive_request(store, {"action": "dismiss", "event_id": event})
    first = proactive_request(store, {"action": "dismissed", "before": None})
    assert [item["event_id"] for item in first["suggestions"]] == events[::-1][:20]
    assert first["next_before"] == events[::-1][19]
    second = proactive_request(store, {"action": "dismissed", "before": first["next_before"]})
    assert [item["event_id"] for item in second["suggestions"]] == events[::-1][20:]
    assert second["next_before"] is None
    for invalid in (True, -1, 0, "1", 9007199254740992):
        with pytest.raises(ValueError, match="cursor"):
            proactive_request(store, {"action": "dismissed", "before": invalid})


def test_active_pagination_reaches_all_events_without_repeating(store):
    proactive_request(store, {"action": "consent", "enabled": True})
    for _ in range(22):
        exhaust(store)
    first = proactive_request(store, {"action": "list", "before": None})
    second = proactive_request(store, {"action": "list", "before": first["next_before"]})
    ids = [item["event_id"] for item in first["suggestions"] + second["suggestions"]]
    assert len(ids) == len(set(ids)) == 22 and ids == sorted(ids, reverse=True)
    assert second["next_before"] is None
    with pytest.raises(ValueError, match="cursor"):
        proactive_request(store, {"action": "list", "before": False})


@pytest.mark.parametrize("body", [None, {}, {"action": "consent", "enabled": 1},
    {"action": "review", "event_id": True}, {"action": "dismiss", "event_id": -1},
    {"action": "list", "extra": True}])
def test_invalid_requests_do_not_change_consent(store, body):
    with pytest.raises(ValueError):
        proactive_request(store, body)
    assert not proactive_request(store, {"action": "list"})["enabled"]


def test_local_endpoint_requires_authentication(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-proactive-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/v1/proactive-assistance"
        headers = {"Authorization": "Bearer synthetic-proactive-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}

        def send(body, authenticated=True):
            req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers if authenticated else {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5) as response:
                return json.load(response)

        with pytest.raises(urllib.error.HTTPError) as denied:
            send({"action": "consent", "enabled": True}, False)
        assert denied.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as invalid:
            send({"action": "consent", "enabled": True, "execute": True})
        assert invalid.value.code == 400
        assert send({"action": "list"}) == {"enabled": False, "restart_enabled": False, "rejection_enabled": False, "suggestions": []}
        assert send({"action": "consent", "enabled": True})["enabled"] is True
    finally:
        server.shutdown(); thread.join(timeout=5); server.server_close()


def reject_milestone(store):
    goal = store.create_goal("Private objective", ["Private criterion"], request_limit=5, token_limit=4000)
    store.set_goal_state(goal["id"], "active")
    job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(job)
    assert store.finish_running_job(job, "completed", result="Private result")
    store.advance_goal_after_completed_job(job)
    step = store.get_goal(goal["id"])["steps"][0]
    store.reject_goal_step(goal["id"], 0, step["id"], job, "Private rejection reason")
    return goal["id"]


def test_rejected_milestone_suggestions_require_separate_future_consent(store):
    old = reject_milestone(store)
    proactive_request(store, {"action": "consent", "enabled": True})
    proactive_request(store, {"action": "restart_consent", "enabled": True})
    assert proactive_request(store, {"action": "list"})["suggestions"] == []
    proactive_request(store, {"action": "rejection_consent", "enabled": True})
    assert proactive_request(store, {"action": "list"})["suggestions"] == []
    ident = reject_milestone(store)
    item, = proactive_request(store, {"action": "list"})["suggestions"]
    assert item["kind"] == "rejection" and item["goal_id"] == ident != old
    assert "Private" not in item["draft"]
    before, jobs = store.get_goal(ident), store.jobs(100)
    assert proactive_request(store, {"action": "review", "event_id": item["event_id"]})["suggestion"] == item
    proactive_request(store, {"action": "dismiss", "event_id": item["event_id"]})
    assert proactive_request(store, {"action": "dismissed"})["suggestions"] == [item]
    proactive_request(store, {"action": "restore", "event_id": item["event_id"]})
    assert store.get_goal(ident) == before and store.jobs(100) == jobs
    proactive_request(store, {"action": "rejection_consent", "enabled": False})
    with pytest.raises(ValueError, match="no longer available"):
        proactive_request(store, {"action": "review", "event_id": item["event_id"]})
    proactive_request(store, {"action": "rejection_consent", "enabled": True})
    assert proactive_request(store, {"action": "list"})["suggestions"] == []


def test_rejected_milestone_changed_checkpoint_invalidates_suggestion(store):
    proactive_request(store, {"action": "rejection_consent", "enabled": True})
    ident = reject_milestone(store)
    item, = proactive_request(store, {"action": "list"})["suggestions"]
    proactive_request(store, {"action": "dismiss", "event_id": item["event_id"]})
    store.stop_goal(ident, "cancelled")
    assert proactive_request(store, {"action": "dismissed"})["suggestions"] == []
    with pytest.raises(ValueError, match="no longer available"):
        proactive_request(store, {"action": "restore", "event_id": item["event_id"]})
