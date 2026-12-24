from pathlib import Path
import json
import pytest
from concurrent.futures import ThreadPoolExecutor

from omnix.store import Store


def test_shared_store_serialises_concurrent_reads_and_writes(tmp_path: Path):
    store = Store(tmp_path / "concurrent.sqlite3")
    session = store.new_session("concurrency")

    def exercise(worker):
        for index in range(30):
            store.create_job(f"job-{worker}-{index}")
            store.add_message(session, "user", f"message-{worker}-{index}")
            assert all("id" in row and "state" in row for row in store.jobs(1000))
            assert all("role" in row and "content" in row for row in store.messages(session))

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(exercise, range(6)))
    assert len(store.jobs(1000)) == 180
    assert len(store.messages(session)) == 180


def test_sessions_messages_and_memory(tmp_path: Path):
    store = Store(tmp_path / "state.sqlite3")
    session = store.new_session("test")
    store.add_message(session, "user", "hello")
    assert store.messages(session) == [{"role": "user", "content": "hello"}]
    store.remember("project", "OMNI-X")
    assert store.recall("omni") == [{"key": "project", "value": "OMNI-X"}]


def test_provider_health_is_additive_and_persistent(tmp_path: Path):
    store = Store(tmp_path / "state.sqlite3")
    store.record_provider_health("omniroute", True, 42.5)
    store.record_provider_health("omniroute", False, 81.0, "rate limit")
    row = store.provider_health("omniroute")["omniroute"]
    assert row["healthy"] == 0
    assert row["successes"] == 1
    assert row["failures"] == 1
    assert row["last_error"] == "rate limit"


def test_provider_failure_categories_are_persistent(tmp_path: Path):
    store = Store(tmp_path / "failures.sqlite3")
    store.record_provider_failure("omniroute", "502", "bad gateway", 123.4)
    store.record_provider_failure("omniroute", "401", "credential required", 20.0)
    rows = store.db.execute("SELECT category,latency_ms FROM provider_failures ORDER BY id").fetchall()
    assert [(row["category"], row["latency_ms"]) for row in rows] == [("502", 123.4), ("401", 20.0)]


def test_model_health_records_probe_evidence_and_percentiles(tmp_path: Path):
    store = Store(tmp_path / "models.sqlite3")
    store.record_model_probe({"model": "free-a", "upstream": "gateway", "available": True, "tool_verified": True, "successes": 1, "latency_ms": 20, "input_tokens": 4, "output_tokens": 5})
    store.record_model_probe({"model": "free-a", "upstream": "gateway", "available": True, "tool_verified": True, "successes": 1, "latency_ms": 40, "input_tokens": 6, "output_tokens": 7})
    row = store.model_health("free-a")["free-a"]
    assert row["tested"] == 1
    assert row["available"] == 1
    assert row["tool_verified"] == 1
    assert row["successes"] == 2
    assert row["input_tokens"] == 10
    assert row["output_tokens"] == 12
    assert row["p50_latency_ms"] == 40
    assert row["p95_latency_ms"] == 40
    store.record_model_tool_result("free-a", True)
    assert store.model_health("free-a")["free-a"]["tool_successes"] == 1


def test_store_backup_and_restore(tmp_path: Path):
    live = tmp_path / "live.sqlite3"
    backup = tmp_path / "backup.sqlite3"
    restored = tmp_path / "restored.sqlite3"
    store = Store(live)
    session = store.new_session("backup test")
    store.add_message(session, "user", "preserve me")
    store.backup(backup)
    Store.restore(backup, restored)
    assert Store(restored).messages(session)[0]["content"] == "preserve me"


def test_canvas_layout_is_persistent_and_bounded(tmp_path: Path):
    store = Store(tmp_path / "canvas.sqlite3")
    store.save_canvas([{"id": "note-1", "path": "alpha.md", "x": 20, "y": 30}], [], {"x": 0, "y": 0, "zoom": 1})
    reopened = Store(tmp_path / "canvas.sqlite3")
    assert reopened.canvas()["nodes"][0]["path"] == "alpha.md"


def test_memory_suggestion_requires_explicit_approval(tmp_path: Path):
    store = Store(tmp_path / "memory.sqlite3")
    ident = store.add_memory_suggestion("preferred_editor", "Neovim", source="test")
    assert store.recall("Neovim") == []
    store.decide_memory_suggestion(ident, "approved")
    assert store.recall("Neovim") == [{"key": "preferred_editor", "value": "Neovim"}]
    store.decide_memory_suggestion(ident, "deleted")
    assert store.memory_suggestions("deleted")[0]["id"] == ident


def test_rejected_or_approved_suggestion_cannot_be_replayed(tmp_path: Path):
    store = Store(tmp_path / "memory.sqlite3")
    rejected = store.add_memory_suggestion("topic", "untrusted")
    store.decide_memory_suggestion(rejected, "rejected")
    with pytest.raises(ValueError, match="already been decided"):
        store.decide_memory_suggestion(rejected, "approved")
    assert store.recall("untrusted") == []
    approved = store.add_memory_suggestion("topic", "reviewed")
    store.decide_memory_suggestion(approved, "approved")
    with pytest.raises(ValueError, match="already been decided"):
        store.decide_memory_suggestion(approved, "approved", memory_value="changed")
    assert store.recall("reviewed") == [{"key": "topic", "value": "reviewed"}]


def test_task_learning_is_bounded_task_scoped_and_requires_review(tmp_path: Path):
    store = Store(tmp_path / "learning.sqlite3")
    team_id = store.save_workforce("Synthetic team", [{"role": "Researcher", "prompt": "Original instructions"}], "shared context")
    team_before = next(team for team in store.workforce() if team["id"] == team_id)
    parent = store.create_job("team task")
    child = store.create_job("private specialist prompt", parent_job_id=parent, delegation_role="Researcher")
    store.finish_job(child, "completed", result="private result must not enter learning evidence")
    with pytest.raises(ValueError, match="completed or failed task"):
        store.evaluate_task_learning(parent, 5)
    store.finish_job(parent, "completed", result="parent result")
    store.record_usage(child, "fixture-provider", "fixture-model", 120, 30)
    store.record_usage(child, "fixture-provider", "fixture-model", 0, 0)
    review = store.evaluate_task_learning(child, 4, "Use fewer repeated checks", "Give the final answer as one concise summary")
    assert review["agent_role"] == "Researcher"
    assert review["state"] == "pending"
    assert review["evidence"]["task_state"] == "completed"
    assert "private specialist prompt" not in json.dumps(review)
    assert "private result" not in json.dumps(review)
    overview = store.learning_overview()
    assert len(overview["eligible_tasks"]) == 1
    assert {key: overview["eligible_tasks"][0][key] for key in ("id", "preview", "agent_role", "duration_seconds")} == {"id": parent, "preview": "team task", "agent_role": "primary", "duration_seconds": None}
    assert overview["reviews"][0]["id"] == review["id"]
    workforce_history = store.workforce_learning_overview()
    researcher = next(item for item in workforce_history["metrics"] if item["role"] == "Researcher")
    assert workforce_history["roles_are_agent_identities"] is False
    assert researcher["sampled_tasks"] == 1 and researcher["completed"] == 1
    assert researcher["settled_success_rate"] == 1.0
    assert researcher["average_user_rating"] == 4 and researcher["user_rating_count"] == 1
    # A legacy zero pair represents an unreported turn. The measured turn
    # cannot establish the total for the whole task.
    assert researcher["provider_reported_tokens"] == 0
    assert researcher["provider_reported_token_samples"] == 0
    assert researcher["average_provider_reported_tokens"] is None
    assert not ({"prompt", "result", "feedback", "task_id"} & researcher.keys())
    assert "Per-agent outcomes" in workforce_history["limitations"][0]
    assert "not isolated by project or workspace" in workforce_history["limitations"][1]
    approved = store.decide_task_learning(review["id"], "approved")
    assert approved["state"] == "approved"
    assert next(item for item in store.workforce_learning_overview()["metrics"] if item["role"] == "Researcher")["manual_use_approved"] == 1
    assert next(team for team in store.workforce() if team["id"] == team_id) == team_before
    with pytest.raises(ValueError, match="already decided"):
        store.decide_task_learning(review["id"], "rejected")
    assert store.decide_task_learning(review["id"], "deleted") == {"id": review["id"], "state": "deleted"}
    assert store.task_learning(review["id"]) is None
    assert {item["id"] for item in store.learning_overview()["eligible_tasks"]} == {child, parent}
    with pytest.raises(ValueError, match="rating"):
        store.evaluate_task_learning(parent, True)
    with pytest.raises(ValueError, match="1500"):
        store.evaluate_task_learning(parent, 5, "x" * 1501)
    with pytest.raises(ValueError, match="credential"):
        store.evaluate_task_learning(parent, 5, "api_key = synthetic-never-real-secret")


def test_failed_task_outcomes_can_be_learned_without_retaining_error_text(tmp_path: Path):
    store = Store(tmp_path / "failed-learning.sqlite3")
    failed = store.create_job("Synthetic failed task")
    store.db.execute("UPDATE jobs SET attempts=2 WHERE id=?", (failed,))
    store.db.commit()
    store.finish_job(failed, "failed", error="private failure output must not enter learning evidence")
    review = store.evaluate_task_learning(failed, 1, "The scope was too broad")
    assert review["evidence"] == {"task_state": "failed", "attempts": 2, "duration_seconds": None}
    assert "private failure output" not in json.dumps(review)
    assert store.learning_overview()["eligible_tasks"] == []
    assert store.learning_overview()["reviews"][0]["evidence"]["task_state"] == "failed"
    store.db.close()


def test_saved_workforce_agent_identity_revision_attribution_and_experience_are_stable(tmp_path: Path):
    store = Store(tmp_path / "agent-experience.sqlite3")
    team_id = store.save_workforce("Synthetic team", [
        {"role": "Researcher", "prompt": "Find primary sources"},
        {"role": "Reviewer", "prompt": "Check conflicting evidence"},
    ], "Synthetic shared context")
    team, = [item for item in store.workforce() if item["id"] == team_id]
    ids = [item["agent_id"] for item in team["tasks"]]
    assert len(set(ids)) == 2 and all(len(item) == 36 for item in ids)
    store.update_workforce(team_id, team["name"], [
        {**team["tasks"][0], "prompt": "Find and attribute primary sources"}, team["tasks"][1]
    ], team["shared_context"], team["revision"])
    updated, = [item for item in store.workforce() if item["id"] == team_id]
    assert [item["agent_id"] for item in updated["tasks"]] == ids

    parent = store.create_job("Synthetic parent")
    child = store.create_job("private specialist prompt", parent_job_id=parent, delegation_role="Researcher", policy={
        "agent_id": ids[0], "workforce_id": team_id, "workforce_name": team["name"],
        "workforce_revision": updated["revision"],
    })
    store.finish_job(child, "completed", result="private result")
    store.record_usage(child, "fixture-provider", "fixture-model", 40, 20)
    review = store.evaluate_task_learning(child, 5, "Good source attribution")
    assert review["evidence"]["workforce"] == {
        "agent_id": ids[0], "workforce_id": team_id, "workforce_name": team["name"],
        "workforce_revision": updated["revision"],
    }
    history = store.workforce_learning_overview()
    experience, = history["agents"]
    assert (experience["agent_id"], experience["workforce_revision"], experience["observed_tasks"],
            experience["completed"], experience["average_user_rating"], experience["provider_reported_tokens"]) == (
        ids[0], updated["revision"], 1, 1, 5, 60)
    assert not ({"prompt", "result", "task_id", "feedback"} & experience.keys())

    copied_id = store.save_workforce("Copy", updated["tasks"], updated["shared_context"])
    copied, = [item for item in store.workforce() if item["id"] == copied_id]
    assert set(ids).isdisjoint({item["agent_id"] for item in copied["tasks"]})
    store.db.close()


def test_learning_schema_migration_keeps_verified_pre_migration_backup(tmp_path: Path):
    import sqlite3

    path = tmp_path / "existing.sqlite3"
    original = Store(path)
    job = original.create_job("preserve existing work")
    original.db.execute("DROP TABLE task_learning")
    original.db.commit()
    original.db.close()

    migrated = Store(path)
    assert migrated.job(job)["prompt"] == "preserve existing work"
    assert migrated.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='task_learning'").fetchone()
    backups = list(tmp_path.glob("existing.sqlite3.pre-request-budget-*.bak"))
    assert len(backups) == 1
    backup = sqlite3.connect(backups[0])
    try:
        assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert backup.execute("SELECT prompt FROM jobs WHERE id=?", (job,)).fetchone()[0] == "preserve existing work"
        assert not backup.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='task_learning'").fetchone()
    finally:
        backup.close()
