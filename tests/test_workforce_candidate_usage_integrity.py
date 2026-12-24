import sqlite3

from omnix.workforce_candidate_comparison import _observations


def test_historical_candidate_excludes_incomplete_or_invalid_usage():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE jobs(id TEXT,state TEXT,started,finished,updated REAL,parent_job_id TEXT,policy_json TEXT);
        CREATE TABLE delegations(child_job_id TEXT,role TEXT);
        CREATE TABLE usage(task_id TEXT,provider TEXT,model TEXT,input_tokens,output_tokens);
        CREATE TABLE events(task_id TEXT,kind TEXT);
        CREATE TABLE task_learning(task_id TEXT,rating INTEGER);
    """)
    policy = '{"workforce_id":"team","agent_id":"agent","workforce_revision":"revision"}'
    for index, ident in enumerate(("valid", "negative", "partial", "mixed", "badtime")):
        db.execute("INSERT INTO jobs VALUES (?,'completed',?,?,?,'parent',?)",
                   (ident, "invalid" if ident == "badtime" else 10, 12, index, policy))
    db.executemany("INSERT INTO usage VALUES (?,?,?,?,?)", [
        ("valid", "provider", "model", 5, 3), ("negative", "provider", "model", -1, 4),
        ("partial", "provider", "model", 5, 3), ("partial", "provider", "model", None, 4),
        ("mixed", "provider", "model", 4, 1), ("mixed", "other", "model", 4, 1),
        ("badtime", "provider", "model", 2, 1),
    ])
    result = _observations(db, {"workforce_id": "team", "agent_id": "agent", "agent_role": "specialist"}, "revision")
    assert result["settled_tasks"] == 5
    assert result["provider_reported_token_samples"] == 2
    assert result["average_provider_reported_tokens"] == 6
    assert result["provider_model_fingerprint"] is not None
    assert result["duration_samples"] == 4
    db.close()
