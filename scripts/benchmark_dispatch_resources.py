"""Compare bounded dispatch with synthetic pressure using disposable local data."""
from __future__ import annotations

import json
import statistics
import tempfile
import threading
import time
import tracemalloc
from pathlib import Path

from omnix.config import Settings
from omnix.dispatch_resources import DispatchResources
from omnix.store import Store
from omnix.task_service import TaskService


def sample(root: Path, pressure: bool) -> dict:
    store = Store(root / "queue.sqlite")
    lock = threading.Lock()
    active = peak_active = 0

    def execute(_prompt, _session):
        nonlocal active, peak_active
        data = bytearray(4 * 1024 * 1024)
        with lock:
            active += 1
            peak_active = max(peak_active, active)
        try:
            time.sleep(0.08)
            return str(len(data))
        finally:
            with lock:
                active -= 1

    service = TaskService(Settings(mode="FREE"), store=store, workspace=root,
                          executor=execute, max_workers=2)
    service._dispatch_resources = DispatchResources(lambda: 95 if pressure else 50)
    try:
        jobs = [service.enqueue("synthetic workload", start_worker=False) for _ in range(6)]
        tracemalloc.start()
        start = time.perf_counter()
        service.start()
        deadline = start + 20
        while time.perf_counter() < deadline:
            states = [store.job(job)["state"] for job in jobs]
            if all(state == "completed" for state in states):
                break
            if any(state in {"failed", "cancelled"} for state in states):
                raise RuntimeError("Synthetic dispatch failed")
            time.sleep(0.01)
        else:
            raise RuntimeError("Synthetic dispatch timed out")
        elapsed = (time.perf_counter() - start) * 1000
        _, peak = tracemalloc.get_traced_memory()
        return {"elapsed_ms": round(elapsed, 3), "python_peak_bytes": peak, "peak_active_jobs": peak_active}
    finally:
        if tracemalloc.is_tracing():
            tracemalloc.stop()
        service.close()
        store.db.close()


def main() -> None:
    results = {"normal": [], "pressure": []}
    with tempfile.TemporaryDirectory(prefix="omnix-dispatch-benchmark-") as directory:
        for round_number in range(3):
            for pressure in ((False, True) if round_number % 2 == 0 else (True, False)):
                root = Path(directory) / f"{round_number}-{int(pressure)}"
                root.mkdir()
                results["pressure" if pressure else "normal"].append(sample(root, pressure))
    print(json.dumps({"samples": results,
                      "medians": {name: {key: statistics.median(row[key] for row in rows)
                                        for key in rows[0]} for name, rows in results.items()},
                      "scope": "Synthetic memory pressure and Python allocations; excludes native memory and real inference."},
                     sort_keys=True))


if __name__ == "__main__":
    main()
