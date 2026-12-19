import hashlib
import json

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


def test_prepared_handoff_cannot_queue_after_same_step_is_replanned(tmp_path, monkeypatch):
    store = Store(tmp_path / "dispatch.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = store.create_goal("Review synthetic work", ["Verify first result", "Verify second result"])
        store.set_goal_state(goal["id"], "active")
        first = service._queue_goal_step(store.get_goal(goal["id"]))
        store.finish_job(first, "completed", result="Synthetic first result verified")
        store.advance_goal_after_completed_job(first)
        step = store.get_goal(goal["id"])["steps"][0]
        result = store.job(first)["result"]
        store.accept_goal_step(goal["id"], 0, "Owner checked the first result", step["criterion_ids"],
                               expected_step_id=step["id"], expected_job_id=first,
                               result_sha256=hashlib.sha256(result.encode()).hexdigest(), result_excerpt=result)
        original = store.goal_prior_evidence_context

        def change_after_handoff(*args, **kwargs):
            context = original(*args, **kwargs)
            # Simulate a concurrent plan change, even with an unchanged timestamp.
            with store.db:
                steps = json.loads(store.db.execute("SELECT steps_json FROM goals WHERE id=?", (goal["id"],)).fetchone()[0])
                steps[1]["prompt"] += "\nCheck the revised scope."
                store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
            return context

        monkeypatch.setattr(store, "goal_prior_evidence_context", change_after_handoff)
        with pytest.raises(ValueError, match="checkpoint changed"):
            service._queue_goal_step(store.get_goal(goal["id"]))
        assert len(store.jobs(10)) == 1
        assert store.get_goal(goal["id"])["steps"][1]["job_id"] is None
        assert store.request_budget(goal["id"])["used"] == 0
        monkeypatch.setattr(store, "goal_prior_evidence_context", original)
        second = service._queue_goal_step(store.get_goal(goal["id"]))
        assert "Check the revised scope." in store.job(second)["prompt"]
        assert "Synthetic first result verified" in store.job(second)["prompt"]
    finally:
        service.close()
        store.db.close()
