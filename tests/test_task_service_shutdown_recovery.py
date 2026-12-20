"""Shutdown must not leave a poller using a caller-owned SQLite connection."""
import threading

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


def test_close_joins_blocked_startup_recovery_and_stops_before_next_goal(tmp_path, monkeypatch):
    store = Store(tmp_path / "shutdown-recovery.sqlite")
    goals = [store.create_goal("Synthetic recovery", ["Synthetic step"]) for _ in range(2)]
    for goal in goals:
        store.set_goal_state(goal["id"], "active")
    service = TaskService(Settings(), store=store, executor=lambda *_: "unused")
    entered, release, joining, closed = (threading.Event() for _ in range(4))
    original_batch = store.active_goal_batch
    recovered = []
    def blocked_batch(*args):
        batch = original_batch(*args)
        entered.set()
        assert release.wait(10)
        return batch
    monkeypatch.setattr(store, "active_goal_batch", blocked_batch)
    monkeypatch.setattr(service, "_recover_one_goal", lambda goal: recovered.append(goal["id"]))
    closer = None
    try:
        service.start()
        assert entered.wait(5)
        poller = service._thread
        original_join = poller.join
        join_calls = []
        def observed_join(*args, **kwargs):
            join_calls.append((args, kwargs))
            joining.set()
            return original_join(*args, **kwargs)
        monkeypatch.setattr(poller, "join", observed_join)
        def close_service():
            try:
                service.close()
            finally:
                closed.set()
        closer = threading.Thread(target=close_service)
        closer.start()
        assert joining.wait(5)
        assert join_calls == [((), {})], "a timed join could return with the poller still using SQLite"
        assert not closed.is_set()
        # The caller's connection remains usable while close waits.
        assert store.db.execute("SELECT 1").fetchone()[0] == 1
        release.set()
        assert closed.wait(5)
        closer.join()
        assert not poller.is_alive()
        assert recovered == []
        assert all(store.get_goal(g["id"])["steps"][0]["job_id"] is None for g in goals)
    finally:
        release.set()
        if closer:
            closer.join(10)
        service.close()
        store.db.close()
