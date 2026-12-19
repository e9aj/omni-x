"""Optional synthetic benchmark for exact-revision monitoring row filtering.

Run: python scripts/benchmark_workforce_usage_filter.py

This measures an in-memory SQLite read plus Python row processing. It does not
measure a production database, agent quality, provider usage or full UI latency.
No application data or network access is used.
"""

from __future__ import annotations

import json
import sqlite3
import statistics
import sys
import time


def main() -> None:
    unrelated_count = 50_000
    selected_count = 10
    repeats = 7
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("CREATE TABLE usage(task_id TEXT,input_tokens INTEGER,output_tokens INTEGER)")
        connection.execute("CREATE TABLE task_learning(task_id TEXT,rating INTEGER)")
        connection.executemany(
            "INSERT INTO usage VALUES (?,?,?)",
            ((f"unrelated-{index}", index % 17, index % 11) for index in range(unrelated_count)),
        )
        connection.executemany(
            "INSERT INTO task_learning VALUES (?,?)",
            ((f"unrelated-{index}", index % 5 + 1) for index in range(unrelated_count)),
        )
        connection.executemany(
            "INSERT INTO usage VALUES (?,?,?)",
            ((f"selected-{index}", 50, 10) for index in range(selected_count)),
        )
        connection.executemany(
            "INSERT INTO task_learning VALUES (?,?)",
            ((f"selected-{index}", index % 5 + 1) for index in range(selected_count)),
        )
        connection.commit()
        selected = {f"selected-{index}" for index in range(selected_count)}
        selected_json = json.dumps(sorted(selected))

        def scan_all() -> tuple[dict[str, int], dict[str, int]]:
            usage: dict[str, int] = {}
            ratings: dict[str, int] = {}
            for row in connection.execute("SELECT task_id,input_tokens,output_tokens FROM usage WHERE task_id IS NOT NULL"):
                if row["task_id"] in selected:
                    usage[row["task_id"]] = row["input_tokens"] + row["output_tokens"]
            for row in connection.execute("SELECT task_id,rating FROM task_learning WHERE rating IS NOT NULL"):
                if row["task_id"] in selected:
                    ratings[row["task_id"]] = row["rating"]
            return usage, ratings

        def filter_in_sqlite() -> tuple[dict[str, int], dict[str, int]]:
            usage: dict[str, int] = {}
            ratings: dict[str, int] = {}
            for row in connection.execute(
                "SELECT task_id,input_tokens,output_tokens FROM usage WHERE task_id IN (SELECT value FROM json_each(?))",
                (selected_json,),
            ):
                usage[row["task_id"]] = row["input_tokens"] + row["output_tokens"]
            for row in connection.execute(
                "SELECT task_id,rating FROM task_learning WHERE rating IS NOT NULL AND task_id IN (SELECT value FROM json_each(?))",
                (selected_json,),
            ):
                ratings[row["task_id"]] = row["rating"]
            return usage, ratings

        expected = scan_all()
        assert filter_in_sqlite() == expected
        assert len(expected[0]) == len(expected[1]) == selected_count
        timings: dict[str, list[float]] = {"scan_all": [], "filter_in_sqlite": []}
        methods = {"scan_all": scan_all, "filter_in_sqlite": filter_in_sqlite}
        for repeat in range(repeats):
            order = ("scan_all", "filter_in_sqlite") if repeat % 2 == 0 else ("filter_in_sqlite", "scan_all")
            for name in order:
                started = time.perf_counter_ns()
                assert methods[name]() == expected
                timings[name].append((time.perf_counter_ns() - started) / 1_000_000)
        old = statistics.median(timings["scan_all"])
        new = statistics.median(timings["filter_in_sqlite"])
        print(f"SQLite {sqlite3.sqlite_version}; Python {sys.version.split()[0]}; in-memory synthetic data")
        print(f"usage_rows={unrelated_count + selected_count} rating_rows={unrelated_count + selected_count} selected_tasks={selected_count} repeats={repeats}")
        print(f"scan_all_median_ms={old:.3f} filter_in_sqlite_median_ms={new:.3f} ratio={old / new:.2f}x")
        print("Scope: query filtering and Python row processing only; timings vary by machine and cache state.")
    finally:
        connection.close()


if __name__ == "__main__":
    main()
