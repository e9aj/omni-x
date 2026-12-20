import json
import time

import pytest

from omnix.goal_dispatch_window import dispatch_expired, goal_dispatch_window_request
from omnix.store import Store


def configure(store, goal_id, seconds=60):
    body = {"action": "preview", "goal_id": goal_id, "seconds": seconds}
    review = goal_dispatch_window_request(store, body)
    return goal_dispatch_window_request(store, body | {"action": "save", "confirmed": True,
                                                       "review_sha256": review["review_sha256"]})["goal"]


def test_window_review_draft_edit_and_stale_confirmation(tmp_path):
    store = Store(tmp_path / "goal.sqlite3")
    goal = store.create_goal("Local review", ["Check result", "Document evidence"])
    body = {"action": "preview", "goal_id": goal["id"], "seconds": 60}
    review = goal_dispatch_window_request(store, body)
    with pytest.raises(ValueError):
        goal_dispatch_window_request(store, body | {"seconds": True})
    with pytest.raises(ValueError):
        goal_dispatch_window_request(store, body | {"action": "save", "confirmed": False,
                                                    "review_sha256": review["review_sha256"]})
    store.modify_goal_draft(goal["id"], "Updated local review", ["Check result", "Document evidence"], "normal", 20, 100000)
    with pytest.raises(ValueError, match="changed"):
        goal_dispatch_window_request(store, body | {"action": "save", "confirmed": True,
                                                    "review_sha256": review["review_sha256"]})
    configure(store, goal["id"])
    edited = store.modify_goal_draft(goal["id"], "Another local review", ["Check result"], "normal", 20, 100000)
    assert edited["steps"][0]["dispatch_window"] == {"seconds": 60, "started_at": None}
    assert not store.jobs(10)


def test_expiry_blocks_queued_claim_and_resume_without_interrupting_running_work(tmp_path):
    store = Store(tmp_path / "goal.sqlite3")
    goal = store.create_goal("Local review", ["Check result", "Document evidence"])
    configure(store, goal["id"])
    started = store.set_goal_state(goal["id"], "active")
    started_at = started["steps"][0]["dispatch_window"]["started_at"]
    assert started_at is not None
    job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert not dispatch_expired(started["steps"], started_at + 59)
    assert dispatch_expired(started["steps"], started_at + 60)
    assert dispatch_expired(started["steps"], started_at - 1)
    with store.db:
        steps = json.loads(store.db.execute("SELECT steps_json FROM goals WHERE id=?", (goal["id"],)).fetchone()[0])
        steps[0]["dispatch_window"]["started_at"] = time.time() - 61
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
    assert not store.claim_job(job)
    assert store.job(job)["state"] == "cancelled"
    assert store.get_goal(goal["id"])["state"] == "paused"
    with pytest.raises(ValueError, match="window"):
        store.set_goal_state(goal["id"], "active")
    with pytest.raises(ValueError, match="draft"):
        configure(store, goal["id"])


def test_expiry_pauses_next_queue_but_does_not_cancel_running_job(tmp_path):
    store = Store(tmp_path / "goal.sqlite3")
    goal = store.create_goal("Local review", ["Check result", "Document evidence"])
    configure(store, goal["id"])
    store.set_goal_state(goal["id"], "active")
    job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(job)
    with store.db:
        steps = json.loads(store.db.execute("SELECT steps_json FROM goals WHERE id=?", (goal["id"],)).fetchone()[0])
        steps[0]["dispatch_window"]["started_at"] = time.time() - 61
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
    assert store.job(job)["state"] == "running"
    assert store.finish_job(job, "completed", result="Synthetic result evidence")
    store.advance_goal_after_completed_job(job)
    from test_goals import accept_saved
    current = store.get_goal(goal["id"])
    accept_saved(store, goal["id"], 0, "Reviewed synthetic result evidence.", [current["acceptance_criteria"][0]["id"]])
    with pytest.raises(ValueError, match="window"):
        store.queue_goal_step(goal["id"], 1, {"request_budget_id": goal["id"]})
    assert store.get_goal(goal["id"])["state"] == "paused"
    assert len(store.jobs(10)) == 1


def test_invalid_window_fails_closed_and_legacy_goal_is_unchanged(tmp_path):
    store = Store(tmp_path / "goal.sqlite3")
    goal = store.create_goal("Local review", ["Check result"])
    assert not dispatch_expired(goal["steps"], time.time())
    with pytest.raises(ValueError, match="invalid"):
        dispatch_expired([{"dispatch_window": {"seconds": 60, "started_at": float("nan")}}], time.time())
    assert dispatch_expired([{"dispatch_window": {"seconds": 60, "started_at": None}}], time.time())
    store.set_goal_state(goal["id"], "active")
    job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(job)

def test_expiry_blocks_specialist_claim_without_stopping_running_parent(tmp_path):
    store = Store(tmp_path / "goal.sqlite3")
    goal = store.create_goal("Local review", ["Check result"])
    configure(store, goal["id"])
    store.set_goal_state(goal["id"], "active")
    parent = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(parent)
    child = store.create_job("Synthetic specialist", parent_job_id=parent, require_running_parent=True)
    with store.db:
        steps = json.loads(store.db.execute("SELECT steps_json FROM goals WHERE id=?", (goal["id"],)).fetchone()[0])
        steps[0]["dispatch_window"]["started_at"] = time.time() - 61
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
    assert not store.claim_job(child)
    assert store.job(child)["state"] == "cancelled"
    assert store.job(parent)["state"] == "running"
    assert store.get_goal(goal["id"])["state"] == "paused"
