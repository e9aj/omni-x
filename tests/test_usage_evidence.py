import json
import sqlite3
from types import SimpleNamespace

import pytest

from omnix.config import Settings
from omnix.providers import ProviderError
from omnix.routing import Route, Router
from omnix.runtime import AgentRuntime
from omnix.store import Store
from omnix.task_service import _settings_binding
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
        runtime = SimpleNamespace(store=store, evaluation_mode=False)
        route = Route("fixture", "model")
        team_id = store.save_workforce("Fixture", [{"role": "Reviewer", "prompt": "Review evidence"}], "")
        team = next(t for t in store.workforce() if t["id"] == team_id)
        specialist = team["tasks"][0]
        parent = store.create_job("Synthetic parent")
        policy = {"specialist_tools": [], "specialist_model": None, "specialist_connection_id": None,
                  "workforce_id": team_id, "workforce_revision": team["revision"], "agent_id": specialist["agent_id"],
                  "settings_binding": _settings_binding(Settings())}
        prompt = "Shared task context (user supplied):\nSynthetic task\n\nSpecialist assignment:\n" + specialist["prompt"]
        partial, complete = [store.create_job(prompt, parent_job_id=parent, delegation_role="Reviewer", policy=policy)
                             for _ in range(2)]
        AgentRuntime._record_usage(runtime, partial, route, {"prompt_tokens": 10, "completion_tokens": 2}, 1)
        AgentRuntime._record_usage(runtime, partial, route, {"prompt_tokens": 5}, 1)
        AgentRuntime._record_usage(runtime, complete, route, {"prompt_tokens": 8, "completion_tokens": 2}, 1)
        assert unreported_usage_tasks(store.db, [partial, complete]) == {partial}
        assert store.db.execute("SELECT COUNT(*) FROM usage WHERE task_id=?", (partial,)).fetchone()[0] == 1
        rows = store.db.execute("SELECT j.*, 'Reviewer' AS delegation_role FROM jobs j WHERE id IN (?,?)",
                                (partial, complete)).fetchall()
        matched = _groups(store.db, rows)
        assert [entry["id"] for group in matched.values() for entry in group] == [complete]
        complete_row = next(row for row in rows if row["id"] == complete)
        assert _groups(store.db, [dict(complete_row, prompt="Changed assignment")]) == {}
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
        runtime = SimpleNamespace(store=store, evaluation_mode=False)
        record = lambda route, usage, latency: AgentRuntime._record_usage(runtime, "task", route, usage, latency)
        _, route = router.complete([{"role": "user", "content": "fixture"}], record=record)
        assert route.model == "second-free"
        assert unreported_usage_tasks(store.db, ["task"]) == {"task"}
        assert store.db.execute("SELECT SUM(input_tokens) FROM usage WHERE task_id='task'").fetchone()[0] == 10
    finally:
        store.db.close()


def test_controlled_evaluation_rejects_changed_route_identity(tmp_path):
    store = Store(tmp_path / "identity.sqlite")
    try:
        runtime = SimpleNamespace(store=store, evaluation_mode=True,
                                  settings=Settings(provider="omniroute", model="pinned-free"))
        with pytest.raises(RuntimeError, match="route identity changed"):
            AgentRuntime._record_usage(runtime, "task", Route("omniroute", "unexpected"),
                                       {"prompt_tokens": 10, "completion_tokens": 2}, 1)
        assert store.db.execute("SELECT COUNT(*) FROM usage").fetchone()[0] == 0
        assert store.db.execute("SELECT COUNT(*) FROM events WHERE kind='provider_usage_unavailable'").fetchone()[0] == 1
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
