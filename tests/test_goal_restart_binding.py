import json

import pytest

from omnix.store import Store


@pytest.mark.parametrize("state", ["queued", "running"])
@pytest.mark.parametrize("policy", [
    {"goal_id": "goal", "goal_step_id": "step"},
    {"goal_id": "goal", "goal_step_id": "step", "request_budget_id": "other"},
    {"goal_id": "goal", "request_budget_id": "goal"},
    {"goal_step_id": "step"},
])
def test_restart_never_requeues_damaged_goal_binding(tmp_path, state, policy):
    store = Store(tmp_path / "restart-binding.sqlite")
    try:
        job = store.create_job("Synthetic task", policy=policy)
        with store.db:
            store.db.execute("UPDATE jobs SET state=? WHERE id=?", (state, job))
        store.recover_orphaned_jobs()
        recovered = store.job(job)
        assert recovered["state"] == "failed"
        assert recovered["error"] == "interrupted by process restart"
        assert json.loads(recovered["policy_json"]) == policy
    finally:
        store.db.close()


def test_restart_preserves_valid_unstarted_goal_job(tmp_path):
    store = Store(tmp_path / "valid-binding.sqlite")
    try:
        policy = {"goal_id": "goal", "goal_step_id": "step", "request_budget_id": "goal"}
        job = store.create_job("Synthetic task", policy=policy)
        store.recover_orphaned_jobs()
        assert store.job(job)["state"] == "queued"
    finally:
        store.db.close()


@pytest.mark.parametrize("state", ["queued", "running"])
def test_restart_uses_goal_checkpoint_when_policy_lost_all_binding_fields(tmp_path, state):
    store = Store(tmp_path / "lost-binding.sqlite")
    try:
        goal = store.create_goal("Synthetic objective", ["Synthetic milestone"])
        store.set_goal_state(goal["id"], "active")
        job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        with store.db:
            store.db.execute("UPDATE jobs SET state=?,policy_json='{}' WHERE id=?", (state, job))
        store.recover_orphaned_jobs()
        assert store.job(job)["state"] == "failed"
        assert store.job(job)["error"] == "interrupted by process restart"
    finally:
        store.db.close()


def test_restart_blocks_prior_attempt_and_descendants_with_missing_policy(tmp_path):
    store = Store(tmp_path / "ancestry.sqlite")
    try:
        goal = store.create_goal("Synthetic objective", ["Synthetic milestone"])
        store.set_goal_state(goal["id"], "active")
        root = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        prior = store.create_job("Synthetic prior attempt")
        child = store.create_job("Synthetic child", parent_job_id=root)
        grandchild = store.create_job("Synthetic grandchild", parent_job_id=child)
        unrelated = store.create_job("Ordinary synthetic job")
        steps = store.get_goal(goal["id"])["steps"]
        steps[0]["prior_job_ids"] = [prior]
        with store.db:
            store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
            for job in (prior, child, grandchild, unrelated):
                store.db.execute("UPDATE jobs SET state='running',policy_json='{}' WHERE id=?", (job,))
        store.recover_orphaned_jobs()
        assert store.job(prior)["state"] == "failed"
        assert all(store.job(job)["state"] == "cancelled" for job in (child, grandchild))
        assert store.job(unrelated)["state"] == "queued"
    finally:
        store.db.close()


def test_restart_ignores_malformed_unrelated_goal_and_rejects_conflicting_bindings(tmp_path):
    store = Store(tmp_path / "conflict.sqlite")
    try:
        first = store.create_goal("First", ["First milestone"])
        second = store.create_goal("Second", ["Second milestone"])
        damaged = store.create_goal("Damaged", ["Other milestone"])
        store.set_goal_state(first["id"], "active")
        root = store.queue_goal_step(first["id"], 0, {"request_budget_id": first["id"]})
        steps = store.get_goal(second["id"])["steps"]
        steps[0]["job_id"] = root
        with store.db:
            store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), second["id"]))
            store.db.execute("UPDATE goals SET steps_json='{' WHERE id=?", (damaged["id"],))
            store.db.execute("UPDATE jobs SET state='running' WHERE id=?", (root,))
        store.recover_orphaned_jobs()
        assert store.job(root)["state"] == "failed"
    finally:
        store.db.close()
