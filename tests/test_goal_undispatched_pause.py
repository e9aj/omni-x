"""Pausing before dispatch must preserve the bounded Goal retry allowance."""
import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


def test_repeated_pause_resume_and_restart_before_dispatch_preserve_attempts(tmp_path, monkeypatch):
    path = tmp_path / "goal.sqlite"
    store = Store(path)
    service = TaskService(Settings(), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    cancelled = []
    try:
        goal = service.create_goal("Synthetic objective", ["Produce a synthetic result"], request_limit=10, token_limit=5000)
        for index in range(5):
            started = service.goal_action(goal["id"], "start" if index == 0 else "resume")
            job_id = started["task_id"]
            assert store.job(job_id)["state"] == "queued"
            assert started["goal"]["steps"][0]["attempts"] == 1
            paused = service.goal_action(goal["id"], "pause")["goal"]
            cancelled.append(job_id)
            assert paused["state"] == "paused"
            assert paused["steps"][0]["job_id"] is None and paused["steps"][0]["attempts"] == 1
            assert store.job(job_id)["state"] == "cancelled"
            if index == 2:
                service.close()
                store.db.close()
                store = Store(path)
                service = TaskService(Settings(), store=store)
                monkeypatch.setattr(service, "start", lambda: None)
                service._recover_goal_execution()
                assert store.get_goal(goal["id"])["state"] == "paused"
        final = service.goal_action(goal["id"], "resume")
        assert final["task_id"] not in cancelled
        assert final["goal"]["steps"][0]["attempts"] == 1
        assert final["goal"]["request_budget"]["used"] == 0
    finally:
        service.close()
        store.db.close()


def test_changed_unstarted_reservation_fails_closed_on_resume(tmp_path, monkeypatch):
    store = Store(tmp_path / "goal.sqlite")
    service = TaskService(Settings(), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = service.create_goal("Synthetic objective", ["Produce a synthetic result"])
        job_id = service.goal_action(goal["id"], "start")["task_id"]
        service.goal_action(goal["id"], "pause")
        with store.db:
            store.db.execute("UPDATE jobs SET started=1 WHERE id=?", (job_id,))
        with pytest.raises(ValueError, match="reservation changed"):
            service.goal_action(goal["id"], "resume")
        current = store.get_goal(goal["id"])
        assert current["state"] == "paused" and current["steps"][0]["job_id"] is None
        assert len(store.jobs(10)) == 1
    finally:
        service.close()
        store.db.close()


def test_replanning_paused_unstarted_step_releases_only_its_reservation(tmp_path, monkeypatch):
    store = Store(tmp_path / "goal.sqlite")
    service = TaskService(Settings(), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = service.create_goal("Synthetic objective", ["Produce a synthetic result"])
        job = service.goal_action(goal["id"], "start")["task_id"]
        paused = service.goal_action(goal["id"], "pause")["goal"]
        step = paused["steps"][0]
        revised = store.replan_goal_step(goal["id"], 0, step["id"], None, "Produce a revised synthetic result")
        assert revised["steps"][0]["attempts"] == 0
        assert revised["steps"][0]["id"] != step["id"] and store.job(job)["state"] == "cancelled"
        resumed = service.goal_action(goal["id"], "resume")
        assert resumed["goal"]["steps"][0]["attempts"] == 1 and resumed["task_id"] != job
    finally:
        service.close()
        store.db.close()


def test_third_reserved_attempt_can_resume_but_a_dispatched_failure_cannot(tmp_path, monkeypatch):
    store = Store(tmp_path / "goal.sqlite")
    service = TaskService(Settings(), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = service.create_goal("Synthetic objective", ["Produce a synthetic result"])
        job = service.goal_action(goal["id"], "start")["task_id"]
        for attempt in (1, 2):
            assert store.claim_job(job)
            assert store.finish_job(job, "failed", error="synthetic failure")
            service.goal_action(goal["id"], "pause")
            proposal = store.goal_recovery_proposal(goal["id"], 0)
            assert proposal["attempts"] == attempt
            store.review_goal_recovery(goal["id"], 0, proposal["step_id"], job,
                                       proposal["proposal_sha256"], "Checked the saved work and approved a bounded retry.")
            job = service.goal_action(goal["id"], "resume")["task_id"]
        assert store.get_goal(goal["id"])["steps"][0]["attempts"] == 3
        service.goal_action(goal["id"], "pause")
        job = service.goal_action(goal["id"], "resume")["task_id"]
        assert store.get_goal(goal["id"])["steps"][0]["attempts"] == 3
        assert store.claim_job(job)
        assert store.finish_job(job, "failed", error="synthetic failure")
        service.goal_action(goal["id"], "pause")
        with pytest.raises(ValueError, match="retry limit"):
            service.goal_action(goal["id"], "resume")
    finally:
        service.close()
        store.db.close()


@pytest.mark.parametrize("evidence", ["claimed", "started_timestamp", "child"])
def test_uncertain_or_started_jobs_remain_bound_and_require_review(tmp_path, monkeypatch, evidence):
    store = Store(tmp_path / "goal.sqlite")
    service = TaskService(Settings(), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = service.create_goal("Synthetic objective", ["Produce a synthetic result"], request_limit=10, token_limit=5000)
        started = service.goal_action(goal["id"], "start")
        job_id = started["task_id"]
        if evidence == "claimed":
            assert store.claim_job(job_id)
        elif evidence == "started_timestamp":
            with store.db:
                store.db.execute("UPDATE jobs SET started=1 WHERE id=?", (job_id,))
        else:
            store.create_job("Synthetic child", parent_job_id=job_id)
        paused = service.goal_action(goal["id"], "pause")["goal"]
        assert paused["steps"][0]["job_id"] == job_id
        assert paused["steps"][0]["attempts"] == 1
        with pytest.raises(ValueError, match="owner recovery review"):
            service.goal_action(goal["id"], "resume")
    finally:
        service.close()
        store.db.close()
