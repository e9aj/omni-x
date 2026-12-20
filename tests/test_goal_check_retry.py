import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from omnix.config import Settings
from omnix.goal_check_retry import goal_check_retry_request, prepare_corrective_retry, validate_retry_job
from omnix.goal_result_check import goal_json_check_criterion
from omnix.store import Store
from omnix.task_service import TaskService


@pytest.fixture
def setup(tmp_path, monkeypatch):
    settings = Settings(provider="omniroute", model="fixture/free", mode="FREE", allow_paid=False,
                        free_models=["fixture/free"], tool_policy="allow")
    store = Store(tmp_path / "retry.sqlite")
    service = TaskService(settings, store=store, workspace=tmp_path / "workspace")
    monkeypatch.setattr(service, "start", lambda: None)
    criterion = goal_json_check_criterion("/status", '"ready"')
    goal = store.create_goal("Review a local fixture", [criterion], request_limit=4, token_limit=4000)
    step = goal["steps"][0]
    goal = store.configure_goal_json_check(goal["id"], 0, step["id"], step["criterion_ids"][0], "/status", '"ready"')
    yield service, store, goal
    service.close()
    store.db.close()


def enable(service, goal):
    body = {"action": "preview", "goal_id": goal["id"], "step_id": goal["steps"][0]["id"], "enabled": True}
    review = goal_check_retry_request(service, body)["review"]
    return goal_check_retry_request(service, {**body, "action": "save", "confirmed": True,
                                             "review_sha256": review["review_sha256"]})["goal"]


def settle(service, store, goal, result):
    if goal["state"] == "draft":
        goal = store.set_goal_state(goal["id"], "active")
    job_id = service._queue_goal_step(goal)
    assert store.claim_job(job_id)
    assert store.finish_running_job(job_id, "completed", result=result)
    return job_id, store.advance_goal_after_completed_job(job_id)


def test_one_reviewed_correction_is_tool_free_and_never_repeats(setup):
    service, store, goal = setup
    goal = enable(service, goal)
    assert not store.jobs(10)
    first, settled = settle(service, store, goal, '{"status":"wrong"}')
    first_row = store.job(first)
    policy = json.loads(first_row["policy_json"])
    assert policy["tool_policy"] == "deny" and policy["allow_paid"] is False
    validate_retry_job(service, first_row, service._job_settings(first_row))
    second = service._queue_goal_cursor_if_ready(settled)
    assert second and second != first
    assert service._queue_goal_cursor_if_ready(store.get_goal(goal["id"])) is None
    current = store.get_goal(goal["id"])
    assert current["steps"][0]["prior_job_ids"] == [first]
    assert current["steps"][0]["attempts"] == 2
    assert store.claim_job(second)
    assert store.finish_running_job(second, "completed", result='{"status":"wrong again"}')
    settled = store.advance_goal_after_completed_job(second)
    assert service._queue_goal_cursor_if_ready(settled) is None
    assert store.get_goal(goal["id"])["state"] == "paused"
    assert len(store.jobs(10)) == 2


def test_default_and_changed_policy_do_not_retry(setup):
    service, store, goal = setup
    goal = enable(service, goal)
    _, settled = settle(service, store, goal, "not JSON")
    service.settings = replace(service.settings, model="other/free", free_models=["other/free"])
    assert service._queue_goal_cursor_if_ready(settled) is None
    assert store.get_goal(goal["id"])["state"] == "paused"
    assert len(store.jobs(10)) == 1


def test_concurrent_preparation_and_exhausted_budget_are_safe(setup):
    service, store, goal = setup
    goal = enable(service, goal)
    _, settled = settle(service, store, goal, "not JSON")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: prepare_corrective_retry(service, settled), range(2)))
    assert sorted(results) == [False, True]
    assert len(store.jobs(10)) == 1
    assert store.get_goal(goal["id"])["steps"][0]["state"] == "pending"


def test_review_staleness_revocation_and_permission_guards(setup):
    service, store, goal = setup
    body = {"action": "preview", "goal_id": goal["id"], "step_id": goal["steps"][0]["id"], "enabled": True}
    review = goal_check_retry_request(service, body)["review"]
    service.settings = replace(service.settings, allow_paid=True)
    with pytest.raises(ValueError):
        goal_check_retry_request(service, {**body, "action": "save", "confirmed": True, "review_sha256": review["review_sha256"]})
    service.settings = replace(service.settings, allow_paid=False)
    goal = enable(service, goal)
    # Revocation remains available when the previously selected route is gone.
    service.settings = replace(service.settings, provider="openai", free_models=[])
    body["enabled"] = False
    review = goal_check_retry_request(service, body)["review"]
    result = goal_check_retry_request(service, {**body, "action": "save", "confirmed": True, "review_sha256": review["review_sha256"]})
    assert "automatic_check_retry" not in result["goal"]["steps"][0]
    assert not store.jobs(10)


def test_exhausted_allowance_preserves_failed_result_for_manual_review(setup):
    service, store, goal = setup
    goal = enable(service, goal)
    _, settled = settle(service, store, goal, "not JSON")
    with store.db:
        store.db.execute("UPDATE request_budgets SET used=limit_count WHERE id=?", (goal["id"],))
    assert not prepare_corrective_retry(service, settled)
    assert service._queue_goal_cursor_if_ready(settled) is None
    assert store.get_goal(goal["id"])["state"] == "paused" and len(store.jobs(10)) == 1


def test_check_change_revokes_retry_authority(setup):
    service, store, goal = setup
    goal = enable(service, goal)
    step = goal["steps"][0]
    updated = store.configure_goal_json_check(goal["id"], 0, step["id"], step["criterion_ids"][0], "/status", '"ready"')
    assert "automatic_check_retry" not in updated["steps"][0]


def test_restart_between_preparation_and_queue_requires_explicit_resume(setup):
    service, store, goal = setup
    goal = enable(service, goal)
    first, settled = settle(service, store, goal, "not JSON")
    assert prepare_corrective_retry(service, settled)
    service._recover_goal_execution()
    current = store.get_goal(goal["id"])
    assert current["state"] == "paused" and current["steps"][0]["prior_job_ids"] == [first]
    service._recover_goal_execution()
    assert len(store.jobs(10)) == 1


@pytest.mark.parametrize("changed", ['{"status":"ready"}', '{"status":"another wrong value"}'])
def test_changed_corrective_source_cannot_queue_after_preparation(setup, changed):
    service, store, goal = setup
    goal = enable(service, goal)
    first, settled = settle(service, store, goal, '{"status":"wrong"}')
    assert prepare_corrective_retry(service, settled)
    with store.db:
        store.db.execute("UPDATE jobs SET result=? WHERE id=?", (changed, first))
    with pytest.raises(ValueError, match="corrective retry source"):
        service._queue_goal_step(store.get_goal(goal["id"]))
    assert len(store.jobs(10)) == 1
    assert store.get_goal(goal["id"])["steps"][0]["attempts"] == 1


def test_changed_source_after_queue_cannot_dispatch(setup, monkeypatch):
    import omnix.task_service as module
    import threading

    service, store, goal = setup
    goal = enable(service, goal)
    first, settled = settle(service, store, goal, '{"status":"wrong"}')
    second = service._queue_goal_cursor_if_ready(settled)
    assert store.claim_job(second)
    row = store.job(second)
    with store.db:
        store.db.execute("UPDATE jobs SET result=? WHERE id=?", ('{"status":"changed"}', first))
    monkeypatch.setattr(module, "AgentRuntime", lambda *_a, **_k: pytest.fail("runtime must not start"))
    with pytest.raises(ValueError, match="corrective retry source"):
        service._run_omnix_job(row, threading.Event(), second)
    assert len(store.jobs(10)) == 2


def test_legacy_unbound_corrective_preparation_fails_closed(setup):
    service, store, goal = setup
    goal = enable(service, goal)
    _, settled = settle(service, store, goal, "not JSON")
    assert prepare_corrective_retry(service, settled)
    current = store.get_goal(goal["id"])
    current["steps"][0].pop("automatic_check_retry_source")
    with store.db:
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(current["steps"]), goal["id"]))
    with pytest.raises(ValueError, match="source was not bound"):
        service._queue_goal_step(store.get_goal(goal["id"]))
    assert len(store.jobs(10)) == 1


def test_legacy_failed_correction_can_use_owner_reviewed_recovery(setup):
    service, store, goal = setup
    goal = enable(service, goal)
    first, settled = settle(service, store, goal, "not JSON")
    second = service._queue_goal_cursor_if_ready(settled)
    assert store.claim_job(second)
    assert store.finish_running_job(second, "failed", error="synthetic failure")
    # Simulate a pre-binding persisted correction. The failed attempt is now
    # eligible only for the existing explicit owner recovery process.
    current = store.get_goal(goal["id"])
    current["steps"][0].pop("automatic_check_retry_source")
    with store.db:
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(current["steps"]), goal["id"]))
    store.pause_terminal_goal_after_job(second)
    proposal = store.goal_recovery_proposal(goal["id"], 0)
    store.review_goal_recovery(goal["id"], 0, proposal["step_id"], second,
                               proposal["proposal_sha256"], "Checked the failed attempt and possible effects.")
    prepared = store.reset_goal_step(goal["id"], 0)
    active = store.set_goal_state(goal["id"], "active")
    third = service._queue_goal_step(active)
    assert third not in {first, second}
    assert prepared["steps"][0]["prior_job_ids"] == [first, second]
    assert store.get_goal(goal["id"])["steps"][0]["attempts"] == 3
    assert store.claim_job(third)
    row = store.job(third)
    validate_retry_job(service, row, service._job_settings(row))


def test_rejected_completed_result_replan_removes_old_retry_authority(setup):
    service, store, goal = setup
    goal = enable(service, goal)
    first, settled = settle(service, store, goal, '{"status":"ready"}')
    step = settled["steps"][0]
    store.reject_goal_step(goal["id"], 0, step["id"], first, "Owner requires a revised criterion.")
    revised = store.replan_goal_step(goal["id"], 0, step["id"], first, "Verify the revised local result")
    assert "automatic_check_retry" not in revised["steps"][0]
    active = store.set_goal_state(goal["id"], "active")
    assert service._queue_goal_step(active) != first


def test_runtime_is_tool_free_and_rechecks_route_before_dispatch(setup, monkeypatch):
    import omnix.task_service as module
    service, store, goal = setup
    goal = enable(service, goal)
    active = store.set_goal_state(goal["id"], "active")
    job_id = service._queue_goal_step(active)
    assert store.claim_job(job_id)
    row = store.job(job_id)
    captured = {}

    class Runtime:
        def __init__(self, settings, *_args, **kwargs):
            captured.update(settings=settings, **kwargs)

        def run(self, *_args, **_kwargs):
            return '{"status":"ready"}', None

    monkeypatch.setattr(module, "AgentRuntime", Runtime)
    monkeypatch.setattr(module, "install_runtime_guards", lambda *_: None)
    import threading
    assert service._run_omnix_job(row, threading.Event(), job_id)[0] == '{"status":"ready"}'
    assert captured["evaluation_mode"] and captured["strict_model"] and captured["allowed_tools"] == []
    assert captured["delegate_handler"] is None
    assert captured["settings"].tool_policy == "deny" and captured["settings"].max_steps == 1
    assert captured["settings"].output_token_budget <= 512 and captured["settings"].retry_limit == 0
    service.settings = replace(service.settings, model="other/free", free_models=["other/free"])
    with pytest.raises(RuntimeError, match="configuration changed"):
        service._run_omnix_job(row, threading.Event(), job_id)
