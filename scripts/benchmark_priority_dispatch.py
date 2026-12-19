"""Reproducible, synthetic benchmark for durable OMNI-X dispatch priority.

The optional comparison loads the fixed earlier scheduler source from Git
while using the same current Store, settings and synthetic fixture for both.
No provider, network endpoint, owner workspace or credential is used.
"""
from __future__ import annotations

import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import types

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from omnix.config import Settings  # noqa: E402
from omnix.store import Store  # noqa: E402
from omnix.task_service import TaskService  # noqa: E402

PRIOR_SCHEDULER_REF = "bdf098e6a7e22c2cfa770bdb79f2aa31efb04fa9"


def prior_service_class() -> type[TaskService]:
    """Load only the content-addressed earlier scheduler source for a same-process A/B."""
    source = subprocess.check_output(
        ["git", "show", f"{PRIOR_SCHEDULER_REF}:src/omnix/task_service.py"],
        text=True, timeout=5, cwd=Path(__file__).resolve().parents[1],
    )
    module = types.ModuleType("omnix._priority_benchmark_prior")
    module.__package__ = "omnix"
    exec(compile(source, "<committed-prior-task-service>", "exec"), module.__dict__)
    return module.TaskService


def measure_once(index: int, service_class: type[TaskService] = TaskService) -> dict[str, int | float]:
    with tempfile.TemporaryDirectory(prefix="omnix-priority-benchmark-") as folder:
        root = Path(folder)
        store = Store(root / "jobs.sqlite3")
        first_started = threading.Event()
        release_first = threading.Event()
        high_started = threading.Event()
        started_at: dict[str, float] = {}
        order: list[str] = []
        order_lock = threading.Lock()

        def execute(prompt: str, _session: str | None) -> str:
            with order_lock:
                order.append(prompt)
                if prompt == "high":
                    started_at["high"] = time.perf_counter()
                    high_started.set()
            if prompt == "first":
                first_started.set()
                if not release_first.wait(12):
                    raise TimeoutError("benchmark first job was not released")
            elif prompt.startswith("low-"):
                time.sleep(0.005)
            return "synthetic result"

        service = service_class(
            Settings(mode="FREE", allow_paid=False, max_cost_usd=0.0),
            store, root, executor=execute, max_workers=1,
        )
        try:
            store.create_job("first")
            for number in range(200):
                store.create_job(f"low-{number}")
            service.start()
            if not first_started.wait(5):
                raise TimeoutError("benchmark first job did not start")
            # Give either scheduler the same chance to stage any eager futures.
            time.sleep(0.1)
            with service._inflight_lock:
                inflight = len(service._inflight)
            queued_futures = service._pool._work_queue.qsize()
            high = store.create_job("high")
            with store._lock, store.db:
                store.db.execute("UPDATE jobs SET priority=2 WHERE id=?", (high,))
            service._wake.set()
            released_at = time.perf_counter()
            release_first.set()
            if not high_started.wait(12):
                raise TimeoutError("high-priority benchmark job did not start")
            with order_lock:
                low_before_high = sum(prompt.startswith("low-") for prompt in order[:order.index("high")])
            if store.job(high) is None:
                raise RuntimeError("high-priority benchmark job disappeared")
            return {
                "run": index,
                "inflight_before_high": inflight,
                "executor_futures_before_high": queued_futures,
                "low_started_before_high": low_before_high,
                "high_start_after_release_ms": round((started_at["high"] - released_at) * 1000, 1),
            }
        finally:
            release_first.set()
            service.close()
            store.db.close()


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--compare-prior"]):
        raise SystemExit("usage: python scripts/benchmark_priority_dispatch.py [--compare-prior]")
    current = [measure_once(index + 1) for index in range(3)]
    report: dict[str, object] = {
        "fixture": "200 synthetic low-priority jobs, one blocked worker, then one high-priority job",
        "current": {
            "runs": current,
            "median_high_start_after_release_ms": statistics.median(
                sample["high_start_after_release_ms"] for sample in current
            ),
        },
    }
    if sys.argv[1:] == ["--compare-prior"]:
        previous = prior_service_class()
        prior = [measure_once(index + 1, previous) for index in range(3)]
        report["prior_scheduler_source_ref"] = PRIOR_SCHEDULER_REF
        report["prior"] = {
            "runs": prior,
            "median_high_start_after_release_ms": statistics.median(
                sample["high_start_after_release_ms"] for sample in prior
            ),
        }
    print(json.dumps(report, sort_keys=True))
