import json
import sqlite3
from types import SimpleNamespace

import pytest

from omnix.config import Settings
from omnix.providers import ProviderError
from omnix.routing import Route, Router
from omnix.runtime import AgentRuntime
from omnix.store import Store
from omnix.usage_evidence import USAGE_EVIDENCE_INDEXES, reported_usage, unreported_usage_tasks
from omnix.workforce_matched_comparison import _groups


@pytest.mark.parametrize("usage", [None, {}, {"prompt_tokens": 3},
                                  {"prompt_tokens": True, "completion_tokens": 1},
                                  {"prompt_tokens": -1, "completion_tokens": 1},
                                  {"prompt_tokens": 0, "completion_tokens": 0}])
def test_incomplete_usage_is_not_a_zero_measurement(usage):
    assert reported_usage(usage) is None


def test_incomplete_turn_excludes_entire_task_from_matched_evidence(tmp_path):
    store = Store(tmp_path / "usage.sqlite")
    try:
        runtime = SimpleNamespace(store=store)
        route = Route("fixture", "model")
        AgentRuntime._record_usage(runtime, "partial", route, {"prompt_tokens": 10, "completion_tokens": 2}, 1)
        AgentRuntime._record_usage(runtime, "partial", route, {"prompt_tokens": 5}, 1)
        AgentRuntime._record_usage(runtime, "complete", route, {"prompt_tokens": 8, "completion_tokens": 2}, 1)
        assert unreported_usage_tasks(store.db, ["partial", "complete"]) == {"partial"}
        assert store.db.execute("SELECT COUNT(*) FROM usage WHERE task_id='partial'").fetchone()[0] == 1
        policy = json.dumps({"specialist_tools": [], "specialist_model": None, "specialist_connection_id": None})
        rows = [{"id": ident, "policy_json": policy, "started": 1, "finished": 2, "state": "completed"}
                for ident in ("partial", "complete")]
        matched = _groups(store.db, rows)
        assert [entry["id"] for group in matched.values() for entry in group] == ["complete"]
    finally:
        store.db.close()


def test_failed_fallback_attempt_marks_successful_task_usage_incomplete(monkeypatch, tmp_path):
    class FixtureClient:
        def __init__(self, settings):
            self.model = settings.model

        def complete(self, *_args):
            if self.model == "first-free":
                raise ProviderError("synthetic interruption")
            return {"choices": [{"message": {"content": "fixture"}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 2}}

    monkeypatch.setattr("omnix.routing.ModelClient", FixtureClient)
    store = Store(tmp_path / "fallback.sqlite")
    try:
        router = Router(Settings(provider="omniroute", model="first-free", mode="FREE",
                                 free_models=["first-free", "second-free"]))
        runtime = SimpleNamespace(store=store)
        record = lambda route, usage, latency: AgentRuntime._record_usage(runtime, "task", route, usage, latency)
        _, route = router.complete([{"role": "user", "content": "fixture"}], record=record)
        assert route.model == "second-free"
        assert unreported_usage_tasks(store.db, ["task"]) == {"task"}
        assert store.db.execute("SELECT SUM(input_tokens) FROM usage WHERE task_id='task'").fetchone()[0] == 10
    finally:
        store.db.close()


def test_legacy_zero_usage_does_not_make_partial_task_look_complete(tmp_path):
    store = Store(tmp_path / "legacy.sqlite")
    try:
        store.record_usage("mixed", "fixture", "model", 12, 3)
        store.record_usage("mixed", "fixture", "model", 0, 0)
        store.record_usage("complete", "fixture", "model", 8, 2)
        assert unreported_usage_tasks(store.db, ["mixed", "complete"]) == {"mixed"}
    finally:
        store.db.close()


def test_existing_database_gets_backed_up_partial_indexes_once(tmp_path):
    path = tmp_path / "existing.sqlite"
    store = Store(path)
    store.record_usage("task", "fixture", "model", 12, 3)
    for name in USAGE_EVIDENCE_INDEXES:
        store.db.execute(f"DROP INDEX {name}")  # fixed test-owned names
    store.db.commit()
    store.db.close()
    reopened = Store(path)
    try:
        assert reopened.db.execute("SELECT input_tokens FROM usage WHERE task_id='task'").fetchone()[0] == 12
        names = {row[0] for row in reopened.db.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        assert USAGE_EVIDENCE_INDEXES.keys() <= names
        backups = list(tmp_path.glob("existing.sqlite.pre-request-budget-*.bak"))
        assert len(backups) == 1
        with sqlite3.connect(backups[0]) as backup:
            assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert backup.execute("SELECT input_tokens FROM usage WHERE task_id='task'").fetchone()[0] == 12
    finally:
        reopened.db.close()
    again = Store(path)
    again.db.close()
    assert len(list(tmp_path.glob("existing.sqlite.pre-request-budget-*.bak"))) == 1
