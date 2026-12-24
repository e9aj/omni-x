import sqlite3

from omnix.usage_evidence import measured_duration, validated_usage_by_task


def test_usage_requires_complete_consistent_provider_measurements():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE usage(task_id TEXT, provider TEXT, model TEXT, input_tokens, output_tokens);
        CREATE TABLE events(task_id TEXT, kind TEXT);
    """)
    db.executemany("INSERT INTO usage VALUES (?,?,?,?,?)", [
        ("good", "p", "m", 3, 2), ("good", "p", "m", 2, 1),
        ("negative", "p", "m", -1, 3), ("partial", "p", "m", 3, 2),
        ("partial", "p", "m", None, 2), ("mixed", "p", "m", 1, 2),
        ("mixed", "other", "m", 1, 2), ("missing", "p", "m", 4, 2),
        ("zero", "p", "m", 0, 0), ("route", None, "m", 1, 2),
    ])
    db.execute("INSERT INTO events VALUES ('missing','provider_usage_unavailable')")
    ids = ["good", "negative", "partial", "mixed", "missing", "zero", "route"]
    assert validated_usage_by_task(db, ids) == {"good": {"tokens": 8, "route": ("p", "m")}}
    assert measured_duration(10, 12) == 2
    for started, finished in [(12, 10), (None, 10), ("bad", 10), (1, float("inf"))]:
        assert measured_duration(started, finished) is None
    db.close()
