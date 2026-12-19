"""Reproducible synthetic SQL-only benchmark for Workforce overview usage reads.

This measures no model quality, provider spending or desktop latency. It uses
an in-memory SQLite database and reports equal-result median query timings.
"""
from __future__ import annotations

import sqlite3
import statistics
import time


OLD = """SELECT task_id, SUM(input_tokens + output_tokens),
                 MAX(CASE WHEN input_tokens > 0 OR output_tokens > 0 THEN 1 ELSE 0 END)
          FROM usage WHERE task_id IS NOT NULL GROUP BY task_id"""
NEW = """SELECT task_id, SUM(input_tokens + output_tokens),
                 MAX(CASE WHEN input_tokens > 0 OR output_tokens > 0 THEN 1 ELSE 0 END)
          FROM usage WHERE task_id IN
              (SELECT id FROM jobs WHERE parent_job_id IS NOT NULL ORDER BY updated DESC,id DESC LIMIT ?)
          GROUP BY task_id"""
SELECTED = "SELECT id FROM jobs WHERE parent_job_id IS NOT NULL ORDER BY updated DESC,id DESC LIMIT ?"


def main() -> None:
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE jobs(id TEXT PRIMARY KEY,parent_job_id TEXT,updated REAL)")
    db.execute("CREATE TABLE usage(task_id TEXT,input_tokens INTEGER,output_tokens INTEGER)")
    db.executemany("INSERT INTO jobs VALUES (?,?,?)",
                   ((f"task-{index}", "parent", float(index)) for index in range(50_000)))
    db.executemany("INSERT INTO usage VALUES (?,?,?)",
                   ((f"task-{index}", index % 41, index % 23) for index in range(50_000)))
    selected = {row[0] for row in db.execute(SELECTED, (500,))}

    def read(old: bool) -> tuple[dict[str, tuple[int, int]], float]:
        started = time.perf_counter()
        rows = db.execute(OLD if old else NEW, () if old else (500,)).fetchall()
        elapsed = (time.perf_counter() - started) * 1000
        return {task: (tokens, samples) for task, tokens, samples in rows if task in selected}, elapsed

    previous, _ = read(True)
    current, _ = read(False)
    if previous != current or len(current) != 500:
        raise RuntimeError("old and bounded usage aggregates differ")
    timings = {True: [], False: []}
    for index in range(7):
        for old in ((True, False) if index % 2 == 0 else (False, True)):
            result, elapsed = read(old)
            if result != previous:
                raise RuntimeError("usage aggregates changed during benchmark")
            timings[old].append(elapsed)
    old_median = statistics.median(timings[True])
    new_median = statistics.median(timings[False])
    print(f"SQLite usage aggregation: rows=50000 selected_tasks=500 repeats=7 "
          f"old_median_ms={old_median:.3f} bounded_median_ms={new_median:.3f} "
          f"ratio={old_median / new_median:.2f}x (SQL and row projection only)")
    db.close()


if __name__ == "__main__":
    main()
