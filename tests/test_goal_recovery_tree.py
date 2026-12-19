"""Goal recovery reconciliation uses only disposable, synthetic task records."""
import json
import uuid

import pytest

from omnix.goal_recovery_tree import MAX_TASKS
from omnix.store import Store


def failed_goal(store):
    goal = store.create_goal("Review local output", ["Verify the local result"])
    store.set_goal_state(goal["id"], "active")
    job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(job)
    assert store.finish_running_job(job, "failed", error="private fixture error")
    return goal["id"], job


def test_reconciliation_binds_settled_specialists_and_usage_without_exposing_text(tmp_path):
    path = tmp_path / "tree.sqlite"
    store = Store(path)
    try:
        goal, job = failed_goal(store)
        child = store.create_job("private fixture prompt", parent_job_id=job)
        with pytest.raises(ValueError, match="settle"):
            store.goal_recovery_proposal(goal, 0)
        # A settled synthetic specialist can be reconciled with recorded usage.
        with store.db:
            store.db.execute("UPDATE jobs SET state='completed',started=1,finished=2,result=? WHERE id=?",
                             ("private fixture result", child))
            store.db.execute("INSERT INTO usage(task_id,provider,model,input_tokens,output_tokens,estimated_cost,created) "
                             "VALUES (?,?,?,?,?,?,?)", (child, "fixture", "fixture", 12, 5, 0, 3))
        proposal = store.goal_recovery_proposal(goal, 0)
        tree = proposal["task_reconciliation"]
        assert (tree["specialist_tasks"], tree["completed"], tree["failed"]) == (1, 1, 1)
        assert (tree["input_tokens"], tree["output_tokens"], tree["tasks_without_usage"]) == (12, 5, 1)
        assert "private fixture" not in json.dumps(proposal)
        store.review_goal_recovery(goal, 0, proposal["step_id"], job, proposal["proposal_sha256"],
                                   "Checked the local task and its possible effects.")
        with store.db:
            store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("different private result", child))
        changed = store.goal_recovery_proposal(goal, 0)
        assert changed["proposal_sha256"] != proposal["proposal_sha256"]
        with pytest.raises(ValueError, match="changed"):
            store.review_goal_recovery(goal, 0, proposal["step_id"], job, proposal["proposal_sha256"],
                                       "Checked the local task and its possible effects.")
    finally:
        store.db.close()
    reopened = Store(path)
    try:
        assert reopened.goal_recovery_proposal(goal, 0)["proposal_sha256"] == changed["proposal_sha256"]
        with pytest.raises(ValueError, match="owner recovery review"):
            reopened.reset_goal_step(goal, 0)
    finally:
        reopened.db.close()


def test_foreign_prior_attempt_and_oversized_tree_fail_closed(tmp_path):
    store = Store(tmp_path / "invalid.sqlite")
    try:
        goal, job = failed_goal(store)
        other_goal, other_job = failed_goal(store)
        steps = store.get_goal(goal)["steps"]
        steps[0]["prior_job_ids"] = [other_job]
        with store.db:
            store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal))
        with pytest.raises(ValueError, match="binding"):
            store.goal_recovery_proposal(goal, 0)
        steps[0].pop("prior_job_ids")
        with store.db:
            store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal))
            for _ in range(MAX_TASKS):
                store.db.execute("INSERT INTO jobs(id,parent_job_id,prompt,state,created,updated,policy_json) "
                                 "VALUES (?,?,?,'cancelled',1,1,'{}')", (str(uuid.uuid4()), job, "fixture"))
        with pytest.raises(ValueError, match="limit"):
            store.goal_recovery_proposal(goal, 0)
    finally:
        store.db.close()
