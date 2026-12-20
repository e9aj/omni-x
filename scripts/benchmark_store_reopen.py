"""Measure Store construction on a disposable synthetic database.

This measures repeated in-process connections with uncontrolled OS caches.
It does not measure WebView, process-cold or owner-database startup.
"""
import argparse
import json
from pathlib import Path
import statistics
import tempfile
import time

from omnix.store import Store


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=100)
    args = parser.parse_args()
    if not 1 <= args.runs <= 1000:
        parser.error("runs must be between 1 and 1000")
    with tempfile.TemporaryDirectory(prefix="omnix-store-benchmark-") as directory:
        path = Path(directory) / "synthetic.sqlite3"
        initial = Store(path)
        initial.db.close()
        samples = []
        for _ in range(args.runs):
            start = time.perf_counter_ns()
            store = Store(path)
            samples.append((time.perf_counter_ns() - start) / 1e6)
            store.db.close()
    print(json.dumps({"runs": args.runs, "median_ms": round(statistics.median(samples), 3),
                      "scope": "same-process synthetic database reopen; OS caches uncontrolled"}, sort_keys=True))


if __name__ == "__main__":
    main()
