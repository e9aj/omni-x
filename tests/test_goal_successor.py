from concurrent.futures import ThreadPoolExecutor
import hashlib
import json

import pytest

from omnix.config import Settings
from omnix.goal_dependency_add import goal_dependency_add
from omnix.store import Store
from omnix.task_service import TaskService


@pytest.fixture
def stopped_goal(tmp_path, monkeypatch):
    store = Store(tmp_path / "successor.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    goal = store.create_goal("Review synthetic deliverable", ["Verify first result", "Verify second result", "Verify third result"],
                             request_limit=2, token_limit=5000)
    goal = store.set_goal_state(goal["id"], "paused")
    relation = {"action": "preview", "source_step_id": goal["steps"][1]["id"],
                "target_step_id": goal["steps"][2]["id"], "reason": "The third item requires the second result."}
    preview = goal_dependency_add(store, goal["id"], relation)["review"]
    goal = goal_dependency_add(store, goal["id"], relation | {
        "action": "save", "review_sha256": preview["review_sha256"], "confirmed": True})["goal"]
    store.set_goal_state(goal["id"], "active")
    first = service._queue_goal_step(store.get_goal(goal["id"]))
    assert store.claim_job(first)
    result = "Synthetic first result"
    assert store.finish_running_job(first, "completed", result=result)
    store.advance_goal_after_completed_job(first)
    step = store.get_goal(goal["id"])["steps"][0]
    store.accept_goal_step(goal["id"], 0, "Owner reviewed the first result.", step["criterion_ids"],
                           expected_step_id=step["id"], expected_job_id=first,
                           result_sha256=hashlib.sha256(result.encode()).hexdigest(), result_excerpt=result)
    second = service._queue_goal_step(store.get_goal(goal["id"]))
    assert store.claim_job(second)
    assert store.finish_running_job(second, "failed", error="Synthetic failure")
    store.set_goal_state(goal["id"], "paused")
    with store.db:
        store.db.execute("UPDATE request_budgets SET used=limit_count WHERE id=?", (goal["id"],))
    yield service, store, goal["id"]
    service.close()
    store.db.close()


def preview(service, ident):
    return service.goal_action(ident, "preview_successor", request_limit=5, token_limit=9000,
                               owner_note="I checked the prior task and its possible effects.")["review"]


def create(service, ident, review):
    return service.goal_action(ident, "create_successor", request_limit=5, token_limit=9000,
                               owner_note=review["owner_note"], proposal_sha256=review["review_sha256"])


def test_successor_is_unstarted_unpaid_and_preserves_remaining_edges(stopped_goal):
    service, store, ident = stopped_goal
    original = store.get_goal(ident)
    review = preview(service, ident)
    assert [r["criterion"] for r in review["remaining"]] == ["Verify second result", "Verify third result"]
    count = store.db.execute("SELECT count(*) FROM jobs").fetchone()[0]
    response = create(service, ident, review)
    draft = response["goal"]
    assert response["task_id"] is None and response["continued"] is False
    assert draft["state"] == "draft" and not draft["paid_authorized"]
    assert draft["workforce_id"] is None and draft["workforce_revision"] is None
    assert draft["request_budget"]["used"] == 0 and draft["token_budget"]["reserved"] == 0
    assert draft["steps"][1]["depends_on"] == [draft["steps"][0]["id"]]
    assert all(not s.get("job_id") and not s.get("attempts") for s in draft["steps"])
    source = store.get_goal(ident)
    assert {k: v for k, v in source.items() if k != "history"} == {k: v for k, v in original.items() if k != "history"}
    assert source["history"][:-1] == original["history"]
    assert store.db.execute("SELECT count(*) FROM jobs").fetchone()[0] == count
    event = store.db.execute("SELECT detail FROM events WHERE task_id=? AND kind='goal_successor_created'", (ident,)).fetchone()
    assert json.loads(event["detail"])["successor_id"] == draft["id"]
    with pytest.raises(ValueError, match="already created"):
        create(service, ident, review)


def test_stale_review_and_changed_evidence_do_not_create(stopped_goal):
    service, store, ident = stopped_goal
    review = preview(service, ident)
    with pytest.raises(ValueError, match="changed"):
        create(service, ident, review | {"review_sha256": "a" * 64})
    with store.db:
        store.db.execute("UPDATE token_budgets SET reserved=reserved+1 WHERE id=?", (ident,))
    with pytest.raises(ValueError, match="changed"):
        create(service, ident, review)
    assert store.db.execute("SELECT count(*) FROM goals").fetchone()[0] == 1


def test_concurrent_creation_cannot_duplicate_drafts(stopped_goal):
    service, store, ident = stopped_goal
    review = preview(service, ident)

    def attempt(_):
        try:
            return create(service, ident, review)["goal"]["id"]
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        result = list(pool.map(attempt, range(2)))
    assert sum(item is not None for item in result) == 1
    assert store.db.execute("SELECT count(*) FROM goals").fetchone()[0] == 2


def test_source_must_be_stopped_and_note_non_sensitive(stopped_goal):
    service, store, ident = stopped_goal
    with pytest.raises(ValueError):
        service.goal_action(ident, "preview_successor", request_limit=5, token_limit=9000,
                            owner_note="api_key=example with a long reason")
    with store.db:
        store.db.execute("UPDATE request_budgets SET used=0 WHERE id=?", (ident,))
    with pytest.raises(ValueError, match="retry allowance"):
        preview(service, ident)


def test_successor_discloses_source_only_prerequisite(stopped_goal):
    service, store, ident = stopped_goal
    steps = store.get_goal(ident)["steps"]
    steps[2]["depends_on"].append(steps[0]["id"])
    with store.db:
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), ident))
    review = preview(service, ident)
    assert review["remaining"][0]["source_prerequisites"] == []
    assert review["remaining"][1]["source_prerequisites"] == [{
        "step_id": steps[0]["id"], "milestone": 1, "criterion": "Verify first result",
        "result_sha256": steps[0]["result_binding"]["result_sha256"],
    }]
    draft = create(service, ident, review)["goal"]
    assert draft["steps"][1]["depends_on"] == [draft["steps"][0]["id"]]
