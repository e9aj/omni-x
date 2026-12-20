"""Dispatch selection stays bounded and preserves priority and claim authority."""

import threading

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


def test_projection_preserves_priority_fifo_exclusions_and_privacy(tmp_path):
    store = Store(tmp_path / "queue.sqlite")
    try:
        low = store.create_job("synthetic low", policy={})
        first = store.create_job("synthetic first", policy={})
        second = store.create_job("synthetic second", policy={})
        cancelled = store.create_job("synthetic cancelled", policy={})
        with store.db:
            store.db.execute("UPDATE jobs SET priority=2,created=10 WHERE id=?", (first,))
            store.db.execute("UPDATE jobs SET priority=2,created=20 WHERE id=?", (second,))
        store.cancel_job(cancelled)
        columns = []

        def authorise(action, table, column, *_):
            if action == 20 and table == "jobs":  # SQLITE_READ
                columns.append(column)
            return 0  # SQLITE_OK

        store.db.set_authorizer(authorise)
        try:
            assert store.queued_job_ids(2, {first}) == [second, low]
            assert store.queued_job_ids(1, set()) == [first]
        finally:
            store.db.set_authorizer(None)
        assert set(columns) <= {"id", "state", "priority", "created"}
        with pytest.raises(ValueError):
            store.queued_job_ids(0, set())
        with pytest.raises(ValueError):
            store.queued_job_ids(1001, set())
        with pytest.raises(ValueError):
            store.queued_job_ids(1, [])
    finally:
        store.db.close()


def test_claim_race_still_has_single_winner(tmp_path):
    path = tmp_path / "claim.sqlite"
    first, second = Store(path), Store(path)
    try:
        job = first.create_job("synthetic", policy={})
        assert first.queued_job_ids(1, set()) == second.queued_job_ids(1, set()) == [job]
        barrier = threading.Barrier(2)
        results = []

        def claim(store):
            barrier.wait(timeout=5)
            results.append(store.claim_job(job))

        threads = [threading.Thread(target=claim, args=(store,)) for store in (first, second)]
        for thread in threads: thread.start()
        for thread in threads: thread.join(5)
        assert sorted(results) == [False, True]
    finally:
        first.db.close(); second.db.close()


def test_worker_wakes_and_dispatches_new_priority_after_slot_frees(tmp_path):
    store = Store(tmp_path / "wake.sqlite")
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    seen = []

    def execute(prompt, _session):
        seen.append(prompt)
        if prompt == "first":
            entered.set()
            assert release.wait(5)
        if prompt == "high":
            finished.set()
        return "synthetic result"

    service = TaskService(Settings(mode="FREE"), store=store, executor=execute, max_workers=1)
    try:
        first = store.create_job("first", policy={})
        service.start()
        assert entered.wait(5)
        low = store.create_job("low", policy={})
        high = store.create_job("high", policy={})
        cancelled = store.create_job("cancelled", policy={})
        with store.db:
            store.db.execute("UPDATE jobs SET priority=2 WHERE id=?", (high,))
        assert service.cancel(cancelled)
        service._wake.set(); release.set()
        assert finished.wait(5)
        assert seen[:2] == ["first", "high"] and "cancelled" not in seen
        assert store.job(first)["state"] == "completed"
        assert store.job(low)["state"] in {"queued", "running", "completed"}
    finally:
        release.set(); service.close(); store.db.close()
