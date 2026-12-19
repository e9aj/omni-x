import json

import pytest

from omnix import store as store_module
from omnix.store import Store


@pytest.mark.parametrize(("state", "error", "started", "category", "guidance"), [
    ("cancelled", "private cancellation", True, "cancelled", "work already completed"),
    ("failed", "task deadline exceeded", True, "deadline", "independently verifiable"),
    ("failed", "interrupted by process restart", True, "interrupted_restart", "Reconcile"),
    ("failed", "private failure", False, "not_recorded_started", "read-only verification"),
    ("failed", "private failure", True, "execution_failed", "first unmet acceptance"),
])
def test_reviewed_recovery_uses_exact_category_plan_after_restart(
        tmp_path, state, error, started, category, guidance):
    path = tmp_path / "goal-plan.sqlite"
    store = Store(path)
    try:
        goal = store.create_goal("Review local output", ["Verify the local result"])
        store.set_goal_state(goal["id"], "active")
        job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(job)
        assert store.finish_running_job(job, state, error=error)
        if not started:
            with store.db:
                store.db.execute("UPDATE jobs SET started=NULL WHERE id=?", (job,))
        proposal = store.goal_recovery_proposal(goal["id"], 0)
        assert proposal["failure_category"] == category
        assert proposal["recovery_plan_version"] == 1
        assert guidance in proposal["recovery_plan"]
        assert error not in json.dumps(proposal)
        with pytest.raises(ValueError, match="owner recovery review"):
            store.reset_goal_step(goal["id"], 0)
        store.review_goal_recovery(goal["id"], 0, proposal["step_id"], job,
                                   proposal["proposal_sha256"], "Checked the saved task and its possible effects.")
    finally:
        store.db.close()
    reopened = Store(path)
    try:
        assert reopened.goal_recovery_proposal(goal["id"], 0)["proposal_sha256"] == proposal["proposal_sha256"]
        prepared = reopened.reset_goal_step(goal["id"], 0)
        step = prepared["steps"][0]
        assert proposal["recovery_plan"] in step["recovery_instruction"]
        assert error not in step["recovery_instruction"]
        assert prepared["acceptance_criteria"] == goal["acceptance_criteria"]
        assert prepared["request_budget"] == goal["request_budget"]
        assert step["prior_job_ids"] == [job]
    finally:
        reopened.db.close()


def test_changed_plan_requires_new_exact_review(tmp_path, monkeypatch):
    store = Store(tmp_path / "changed-plan.sqlite")
    try:
        goal = store.create_goal("Review local output", ["Verify the local result"])
        store.set_goal_state(goal["id"], "active")
        job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(job)
        assert store.finish_running_job(job, "failed", error="task deadline exceeded")
        original = store.goal_recovery_proposal(goal["id"], 0)
        store.review_goal_recovery(goal["id"], 0, original["step_id"], job,
                                   original["proposal_sha256"], "Checked the saved task and its possible effects.")
        monkeypatch.setitem(store_module._GOAL_RECOVERY_PLANS, "deadline", "Review the remaining local checks.")
        changed = store.goal_recovery_proposal(goal["id"], 0)
        assert changed["proposal_sha256"] != original["proposal_sha256"]
        with pytest.raises(ValueError, match="owner recovery review"):
            store.reset_goal_step(goal["id"], 0)
        with pytest.raises(ValueError, match="changed"):
            store.review_goal_recovery(goal["id"], 0, original["step_id"], job,
                                       original["proposal_sha256"], "Checked the saved task and its possible effects.")
        store.review_goal_recovery(goal["id"], 0, changed["step_id"], job,
                                   changed["proposal_sha256"], "Reviewed the changed plan and current allowance.")
        prepared = store.reset_goal_step(goal["id"], 0)
        assert changed["recovery_plan"] in prepared["steps"][0]["recovery_instruction"]
    finally:
        store.db.close()
