from pathlib import Path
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
