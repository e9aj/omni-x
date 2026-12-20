"""Compare full-row and ID-only dispatch reads using a disposable synthetic store."""

import json
import statistics
import tempfile
import time
import tracemalloc
from pathlib import Path

from omnix.store import Store


def measure(function):
    samples = []
    for _ in range(7):
        start = time.perf_counter()
        result = function()
        samples.append((time.perf_counter() - start) * 1000)
        del result
    tracemalloc.start()
    result = function()
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return result, {"median_ms": round(statistics.median(samples), 3), "python_peak_bytes": peak}


def main():
    with tempfile.TemporaryDirectory(prefix="omnix-queue-benchmark-") as directory:
        store = Store(Path(directory) / "synthetic.sqlite")
        try:
            # Distinct timestamps make the old and new ordering directly comparable.
            with store.db:
                store.db.executemany(
                    "INSERT INTO jobs(id,prompt,state,created,updated,priority,policy_json) VALUES (?,?,?,?,?,?,?)",
                    ((f"synthetic-{i:06}", "x" * 10000, "queued" if i < 2000 else "completed", float(i), float(i),
                      i % 3, '{"synthetic":true}') for i in range(5000)),
                )
            full, before = measure(lambda: store.queued_jobs(1000))
            ids, after = measure(lambda: store.queued_job_ids(1000, set()))
            assert [row["id"] for row in full] == ids
            print(json.dumps({"fixture": {"jobs": 5000, "queued": 2000, "prompt_characters": 10000,
                                          "selected": 1000, "repeats": 7},
                              "full_rows": before, "ids_only": after}, indent=2))
        finally:
            store.db.close()


if __name__ == "__main__":
    main()
