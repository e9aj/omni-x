import threading
import time

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


def wait_until(predicate):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("Synthetic worker did not settle")


def test_cancelled_worker_must_return_before_review_or_retry(tmp_path):
    started, release = threading.Event(), threading.Event()
    calls = []

    def execute(prompt, _session):
        calls.append(prompt)
        started.set()
        assert release.wait(5)
        return "Synthetic result"

    store = Store(tmp_path / "live-recovery.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store, executor=execute)
    try:
        goal = service.create_goal("Review fixture", ["Check local result"])
        job = service.goal_action(goal["id"], "start")["task_id"]
        assert started.wait(5)
        service.goal_action(goal["id"], "pause")
        assert store.job(job)["state"] == "cancelled"
        with pytest.raises(ValueError, match="worker to stop"):
            service.goal_recovery_proposal(goal["id"])
        with pytest.raises(ValueError, match="worker to stop"):
            service.goal_action(goal["id"], "resume")
        other_store = Store(store.path)
        other = TaskService(Settings(mode="FREE"), store=other_store)
        try:
            with pytest.raises(ValueError, match="Another worker owns"):
                other.goal_recovery_proposal(goal["id"])
        finally:
            other.close()
            other_store.db.close()
        assert len(store.jobs(10)) == 1 and len(calls) == 1
        release.set()
        wait_until(lambda: job not in service._inflight)
        proposal = service.goal_recovery_proposal(goal["id"])
        service.goal_action(goal["id"], "review_recovery", step_index=0,
            expected_step_id=proposal["step_id"], expected_job_id=job,
            proposal_sha256=proposal["proposal_sha256"],
            owner_note="Checked the fixture and confirmed the remaining work.")
        # Recheck at Resume even if the earlier review succeeded.
        with service._inflight_lock:
            service._inflight.add(job)
        try:
            with pytest.raises(ValueError, match="worker to stop"):
                service.goal_action(goal["id"], "resume")
        finally:
            with service._inflight_lock:
                service._inflight.discard(job)
        retry = service.goal_action(goal["id"], "resume")["task_id"]
        assert retry != job
        wait_until(lambda: store.job(retry)["state"] == "completed")
        assert len(calls) == 2
    finally:
        release.set()
        service.close()
        store.db.close()
