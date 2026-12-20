"""Memory-aware scheduling remains bounded and never stops the durable worker."""
import threading
import time

from omnix.config import Settings
from omnix.dispatch_resources import DispatchResources, SAMPLE_SECONDS, memory_load_percent
from omnix.store import Store
from omnix.task_service import TaskService


def test_pressure_hysteresis_sampling_and_unavailable_metrics():
    now = [0.0]
    loads = iter([89, 90, 88, 85, None, 99])
    resources = DispatchResources(lambda: next(loads), lambda: now[0])
    assert resources.capacity(4) == 4
    now[0] += SAMPLE_SECONDS
    assert resources.capacity(4) == 2
    assert resources.capacity(1) == 1
    now[0] += SAMPLE_SECONDS / 2
    assert resources.capacity(4) == 2  # No new sample.
    now[0] += SAMPLE_SECONDS / 2
    assert resources.capacity(4) == 2
    now[0] += SAMPLE_SECONDS
    assert resources.capacity(4) == 4
    now[0] += SAMPLE_SECONDS
    assert resources.capacity(4) == 4
    now[0] += SAMPLE_SECONDS
    assert resources.capacity(2) == 1


def test_missing_or_failed_telemetry_does_not_block():
    def failed():
        raise OSError("synthetic telemetry failure")
    assert DispatchResources(failed).capacity(2) == 2
    assert DispatchResources(lambda: float("nan")).capacity(2) == 2
    load = memory_load_percent()
    assert load is None or 0 <= load <= 100


def test_pressure_defers_only_extra_jobs_and_wakes_on_recovery(tmp_path):
    store = Store(tmp_path / "queue.sqlite")
    first_started, second_started, release = (threading.Event() for _ in range(3))
    pressure = threading.Event()
    pressure.set()

    class Capacity:
        def capacity(self, maximum):
            return 1 if pressure.is_set() else maximum

    def execute(prompt, _session):
        if prompt == "first":
            first_started.set()
            if not release.wait(5):
                raise RuntimeError("synthetic timeout")
        else:
            second_started.set()
        return "synthetic result"

    service = TaskService(Settings(), store=store, executor=execute, max_workers=2)
    service._dispatch_resources = Capacity()
    try:
        first = service.enqueue("first", start_worker=False)
        second = service.enqueue("second", start_worker=False)
        service.start()
        assert first_started.wait(5)
        assert not second_started.wait(0.15)
        assert store.job(second)["state"] == "queued"
        pressure.clear()
        service._wake.set()
        assert second_started.wait(5)
        release.set()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and store.job(first)["state"] != "completed":
            time.sleep(0.01)
        assert store.job(first)["state"] == "completed"
    finally:
        release.set()
        service.close()
        store.db.close()
