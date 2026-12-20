import json
import sqlite3

import pytest

from omnix.store import Store
from omnix.workforce_token_regression import token_regression_evidence, valid_token_regression


def seed(store, *, tokens=(100, 100, 100, 300, 300, 300), ratings=(4, 4, 4, 4, 4, 4),
         routes=None, missing_turn=False, failed=()):
    team_id = store.save_workforce("Synthetic team", [{"role": "Reviewer", "prompt": "Review evidence"}], "")
    team = next(t for t in store.workforce() if t["id"] == team_id)
    parent = store.create_job("synthetic parent")
    ids = []
    for index, (amount, rating) in enumerate(zip(tokens, ratings)):
        prompt = ("Goal milestone:\nprivate synthetic assignment\n\nSpecialist role: Reviewer\n"
                  "Saved specialist instructions:\n" + team["tasks"][0]["prompt"])
        child = store.create_job(prompt, parent_job_id=parent, policy={
            "agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
            "workforce_name": team["name"], "workforce_revision": team["revision"]},
            delegation_role="Reviewer")
        assert store.finish_job(child, "failed" if index in failed else "completed", result="private result")
        store.db.execute("UPDATE jobs SET updated=? WHERE id=?", (100 + index, child))
        store.db.commit()
        store.record_usage(child, *(routes[index] if routes else ("provider", "model")), amount, 0)
        if rating is not None:
            store.evaluate_task_learning(child, rating, "private feedback", "")
        ids.append(child)
    if missing_turn:
        store.event(ids[-1], "provider_usage_unavailable", "Unavailable")
    return team, ids


def sample(store, ids):
    return [store.db.execute("SELECT id,state FROM jobs WHERE id=?", (ident,)).fetchone() for ident in reversed(ids)]


def test_token_regression_is_reviewed_revision_bound_and_private(tmp_path):
    store = Store(tmp_path / "tokens.sqlite3")
    try:
        team, ids = seed(store)
        evidence = token_regression_evidence(store.db, sample(store, ids))
        assert valid_token_regression(evidence)
        assert evidence["older_average_tokens"] == 100
        assert evidence["recent_average_tokens"] == 300
        assert len(evidence["assignment_sha256"]) == 64
        overview = store.workforce_learning_overview()
        proposal = next(p for p in overview["improvement_proposals"] if p["signal"] == "token_regression")
        assert proposal["state"] == "pending" and proposal["evidence_current"]
        assert proposal["evidence"]["token_regression"] == evidence
        assert "private" not in json.dumps(proposal)
        history = store.workforce_improvement_history(proposal["id"])
        assert history["events"][0]["evidence"]["token_regression"] == evidence
        rating = store.db.execute("SELECT id,updated FROM task_learning WHERE task_id=?", (ids[-1],)).fetchone()
        store.correct_task_learning_rating(rating["id"], 1, rating["updated"], "entry_error")
        with pytest.raises(ValueError, match="no longer current"):
            store.decide_workforce_improvement_proposal(proposal["id"], "approved", proposal["evidence_sha256"])
        assert next(t for t in store.workforce() if t["id"] == team["id"])["revision"] == team["revision"]
    finally:
        store.db.close()


@pytest.mark.parametrize("replacement", [
    "Unrelated task with forged attribution",
    "Goal milestone:\ndifferent assignment\n\nSpecialist role: Reviewer\nSaved specialist instructions:\nReview evidence",
])
def test_changed_or_unverified_assignment_blocks_proposal_and_approval(tmp_path, replacement):
    store = Store(tmp_path / "changed.sqlite3")
    try:
        _, ids = seed(store)
        proposal = next(p for p in store.workforce_learning_overview()["improvement_proposals"]
                        if p["signal"] == "token_regression")
        store.db.execute("UPDATE jobs SET prompt=? WHERE id=?", (replacement, ids[-1]))
        store.db.commit()
        assert token_regression_evidence(store.db, sample(store, ids)) is None
        with pytest.raises(ValueError, match="no longer current"):
            store.decide_workforce_improvement_proposal(proposal["id"], "approved", proposal["evidence_sha256"])
        with pytest.raises(ValueError, match="no longer current"):
            store.decide_workforce_improvement_proposal(proposal["id"], "refresh", proposal["evidence_sha256"])
    finally:
        store.db.close()


def test_legacy_token_evidence_requires_fresh_assignment_review(tmp_path):
    store = Store(tmp_path / "legacy.sqlite3")
    try:
        seed(store)
        proposal = next(p for p in store.workforce_learning_overview()["improvement_proposals"]
                        if p["signal"] == "token_regression")
        legacy = proposal["evidence"]
        del legacy["token_regression"]["assignment_sha256"]
        assert valid_token_regression(legacy["token_regression"])
        store.db.execute("UPDATE workforce_improvement_proposals SET evidence_json=? WHERE id=?",
                         (json.dumps(legacy), proposal["id"]))
        store.db.commit()
        legacy_digest = store._improvement_evidence_sha256(legacy)
        with pytest.raises(ValueError, match="evidence changed"):
            store.decide_workforce_improvement_proposal(proposal["id"], "approved", legacy_digest)
        refreshed = store.decide_workforce_improvement_proposal(proposal["id"], "refresh", legacy_digest)
        assert refreshed["evidence"]["token_regression"]["assignment_sha256"]
        assert refreshed["state"] == "pending"
    finally:
        store.db.close()


@pytest.mark.parametrize("kwargs", [
    {"ratings": (4, 4, 4, 4, 4, None)},
    {"ratings": (5, 5, 5, 3, 4, 4)},
    {"routes": [("provider", "model")] * 5 + [("other", "model")]},
    {"missing_turn": True},
    {"tokens": (100, 100, 100, 150, 150, 150)},
    {"tokens": (1000, 1000, 1000, 1200, 1200, 1200)},
    {"failed": (5,)},
])
def test_token_regression_rejects_incomplete_or_noncomparable_evidence(tmp_path, kwargs):
    store = Store(tmp_path / "negative.sqlite3")
    try:
        _, ids = seed(store, **kwargs)
        assert token_regression_evidence(store.db, sample(store, ids)) is None
    finally:
        store.db.close()


def test_token_signal_migration_preserves_backup_and_legacy_proposal(tmp_path):
    path = tmp_path / "migration.sqlite3"
    store = Store(path)
    team, _ = seed(store, tokens=(100, 100, 100, 100, 100, 100))
    store.db.execute("ALTER TABLE workforce_improvement_proposals RENAME TO old_proposals")
    store.db.execute("""CREATE TABLE workforce_improvement_proposals (
        id TEXT PRIMARY KEY, workforce_id TEXT NOT NULL REFERENCES workforce(id) ON DELETE CASCADE,
        agent_id TEXT NOT NULL, source_revision TEXT NOT NULL, agent_role TEXT NOT NULL,
        signal TEXT NOT NULL CHECK(signal IN ('repeated_failures','retry_pressure','low_user_ratings')),
        proposed_instruction TEXT NOT NULL, evidence_json TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('pending','approved','rejected','applied','rolled_back')),
        applied_revision TEXT, created REAL NOT NULL, updated REAL NOT NULL,
        UNIQUE(workforce_id,agent_id,source_revision,signal))""")
    store.db.execute("""INSERT INTO workforce_improvement_proposals
        (id,workforce_id,agent_id,source_revision,agent_role,signal,proposed_instruction,evidence_json,state,created,updated)
        VALUES ('legacy',?,?,?,'Reviewer','retry_pressure','Legacy instruction','{}','pending',1,1)""",
        (team["id"], team["tasks"][0]["agent_id"], team["revision"]))
    store.db.execute("DROP TABLE old_proposals")
    store.db.commit()
    store.db.close()
    migrated = Store(path)
    try:
        assert migrated.db.execute("SELECT proposed_instruction FROM workforce_improvement_proposals WHERE id='legacy'").fetchone()[0] == "Legacy instruction"
        backups = list(tmp_path.glob("migration.sqlite3.pre-request-budget-*.bak"))
        assert len(backups) == 1
        with sqlite3.connect(backups[0]) as backup:
            assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert "token_regression" not in backup.execute("SELECT sql FROM sqlite_master WHERE name='workforce_improvement_proposals'").fetchone()[0]
            assert backup.execute("SELECT id FROM workforce_improvement_proposals").fetchone()[0] == "legacy"
        restored_path = Store.restore(backups[0], tmp_path / "rollback.sqlite3")
        with sqlite3.connect(restored_path) as restored:
            assert restored.execute("SELECT id FROM workforce_improvement_proposals").fetchone()[0] == "legacy"
            assert "token_regression" not in restored.execute("SELECT sql FROM sqlite_master WHERE name='workforce_improvement_proposals'").fetchone()[0]
    finally:
        migrated.db.close()
