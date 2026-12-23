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
