"""Compare bounded usage-evidence queries on synthetic, in-memory SQLite data."""
import argparse
import sqlite3
import statistics
import time

from omnix.usage_evidence import USAGE_EVIDENCE_INDEXES, unreported_usage_tasks


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--events", type=int, default=200_000)
    parser.add_argument("--usage", type=int, default=25_000)
    args = parser.parse_args()
    if not 1 <= args.events <= 1_000_000 or not 1 <= args.usage <= 1_000_000:
        parser.error("row counts must be between 1 and 1,000,000")
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    try:
        db.executescript("CREATE TABLE events(id INTEGER PRIMARY KEY,task_id TEXT,kind TEXT);"
                         "CREATE TABLE usage(id INTEGER PRIMARY KEY,task_id TEXT,input_tokens INTEGER,output_tokens INTEGER);")
        db.executemany("INSERT INTO events(task_id,kind) VALUES(?,?)",
                       ((str(i // 8), "provider_usage_unavailable" if i % 97 == 0 else "step_started") for i in range(args.events)))
        db.executemany("INSERT INTO usage(task_id,input_tokens,output_tokens) VALUES(?,?,?)",
                       ((str(i), 0 if i % 91 == 0 else 10, 0 if i % 91 == 0 else 2) for i in range(args.usage)))
        ids = [str(i) for i in range(1000, 1100)]

        def sample():
            timings = []
            for _ in range(7):
                start = time.perf_counter()
                result = unreported_usage_tasks(db, ids)
                timings.append((time.perf_counter() - start) * 1000)
            return statistics.median(timings), result

        before, expected = sample()
        start = time.perf_counter()
        for statement in USAGE_EVIDENCE_INDEXES.values():
            db.execute(statement)
        build = (time.perf_counter() - start) * 1000
        after, actual = sample()
        if expected != actual:
            raise RuntimeError("indexed query changed evidence")
        print(f"Synthetic events={args.events} usage={args.usage}; median_ms unindexed={before:.2f} "
              f"indexed={after:.2f}; index_build_ms={build:.2f}; results_equal=True")
    finally:
        db.close()


if __name__ == "__main__":
    main()
