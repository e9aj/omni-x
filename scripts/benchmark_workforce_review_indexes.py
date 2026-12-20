"""Compare identical synthetic reconsideration lookups with and without indexes."""
import json
import sqlite3
import statistics
import time

from omnix.workforce_reconsideration_inbox import WORKFORCE_REVIEW_INDEXES, _EVENT, _OLDER, _ORDER, _PAGE


def fixture():
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE workforce_improvement_proposals(id TEXT PRIMARY KEY,workforce_id TEXT,agent_role TEXT,
            source_revision TEXT,signal TEXT,created REAL,evidence_json TEXT,state TEXT);
        CREATE TABLE events(id INTEGER PRIMARY KEY,task_id TEXT,kind TEXT,detail TEXT);
    """)
    db.executemany("INSERT INTO workforce_improvement_proposals VALUES (?,?,?,?,?,?,?,?)", (
        (f"proposal-{i:06}", "team", "reviewer", "revision", "repeated_failures", i, "{}", "rejected")
        for i in range(5000)))
    db.executemany("INSERT INTO events VALUES (?,?,?,?)", (
        (i + 1, f"proposal-{i % 5000:06}", "workforce_improvement_rejected" if i % 20 == 0 else "other", "{}")
        for i in range(100000)))
    db.commit()
    return db


def lookup(db):
    rows = db.execute(_PAGE + _OLDER + _ORDER, (4000, "proposal-004000", 21)).fetchall()
    return rows, [db.execute(_EVENT, (row[0],)).fetchone() for row in rows[:20]]


def main():
    plain = fixture()
    indexed = sqlite3.connect(":memory:")
    try:
        plain.backup(indexed)
        for statement in WORKFORCE_REVIEW_INDEXES.values():
            indexed.execute(statement)
        expected = lookup(plain)
        if lookup(indexed) != expected:
            raise RuntimeError("Indexed results differ")
        times = {"plain": [], "indexed": []}
        for round_number in range(7):
            variants = [("plain", plain), ("indexed", indexed)]
            for label, db in variants[::1 if round_number % 2 == 0 else -1]:
                start = time.perf_counter_ns()
                result = lookup(db)
                elapsed = (time.perf_counter_ns() - start) / 1_000_000
                if result != expected:
                    raise RuntimeError("Lookup results changed")
                times[label].append(elapsed)
        print(json.dumps({"fixture_events": 100000, "fixture_proposals": 5000, "rounds": 7,
                          "median_ms": {key: round(statistics.median(value), 3) for key, value in times.items()}}, indent=2))
    finally:
        plain.close()
        indexed.close()


if __name__ == "__main__":
    main()
