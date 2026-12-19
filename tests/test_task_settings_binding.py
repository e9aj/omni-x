import json
import sqlite3
import threading
from dataclasses import replace

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService, _task_policy


def test_queue_uses_current_selection_and_survives_restart(tmp_path):
    startup = Settings(provider="openai", model="old", mode="FREE")
    current = Settings(provider="omniroute", model="selected", base_url="http://127.0.0.1:20128/v1",
                       mode="SMART", allow_paid=True, max_cost_usd=4, tool_policy="ask",
                       free_models=["selected", "specialist"])
    path = tmp_path / "bound.sqlite3"
    service = TaskService(startup, Store(path), tmp_path, settings_provider=lambda: current)
    try:
        job = service.enqueue("synthetic task", start_worker=False)
        row = service.store.job(job)
        policy = json.loads(row["policy_json"])
        assert policy["settings_binding"]["model"] == "selected"
        assert policy["settings_binding"]["free_models"] == ["selected", "specialist"]
        assert current.base_url not in row["policy_json"]
        assert service._job_settings(row).model == "selected"
    finally:
        service.close()
        service.store.db.close()

    restarted = TaskService(startup, Store(path), tmp_path, settings_provider=lambda: current)
    try:
        assert restarted._job_settings(restarted.store.job(job)).provider == "omniroute"
        for change in ({"provider": "openai"}, {"model": "other"}, {"base_url": "http://127.0.0.1:9999/v1"}):
            saved = current
            current = replace(current, **change)
            with pytest.raises(RuntimeError, match="configuration changed"):
                restarted._job_settings(restarted.store.job(job))
            current = saved
        current = replace(current, mode="FREE", allow_paid=False, tool_policy="deny",
                          max_cost_usd=0, free_models=["selected", "newly-added"])
        effective = restarted._job_settings(restarted.store.job(job))
        assert (effective.mode, effective.allow_paid, effective.tool_policy, effective.max_cost_usd) == ("FREE", False, "deny", 0)
        assert effective.free_models == ["selected"]
    finally:
        restarted.close()
        restarted.store.db.close()


def test_legacy_and_malformed_jobs_never_dispatch(tmp_path, monkeypatch):
    settings = Settings()
    service = TaskService(settings, Store(tmp_path / "legacy.sqlite3"), tmp_path)
    monkeypatch.setattr("omnix.task_service.AgentRuntime", lambda *_a, **_kw: pytest.fail("runtime started"))
    try:
        policy = _task_policy(settings)
        for broken in ({}, {"mode": "FREE"}, {**policy, "settings_binding": {"version": 1}},
                       {**policy, "settings_binding": {**policy["settings_binding"], "version": True}},
                       {**policy, "max_cost_usd": -1}):
            row = {"policy_json": json.dumps(broken), "prompt": "fixture"}
            with pytest.raises(RuntimeError, match="binding unavailable|policy unavailable"):
                service._run_omnix_job(row, threading.Event(), "fixture")
    finally:
        service.close()
        service.store.db.close()


def test_goal_and_swarm_inherit_selection_and_recheck_specialist(tmp_path, monkeypatch):
    startup = Settings(provider="openai", model="old")
    current = Settings(provider="omniroute", model="new", mode="FREE", free_models=["new", "specialist"])
    service = TaskService(startup, Store(tmp_path / "delegation.sqlite3"), tmp_path, settings_provider=lambda: current)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = service.create_goal("Review synthetic evidence", ["Review the evidence"])
        service.goal_action(goal["id"], "start")
        goal = service.store.get_goal(goal["id"])
        goal_job = service.store.job(goal["steps"][0]["job_id"])
        goal_binding = json.loads(goal_job["policy_json"])["settings_binding"]
        assert goal_binding["model"] == "new"
        assert service._job_settings(goal_job).model == "new"

        root = service.start_swarm([{"role": "Reviewer", "prompt": "Review", "model": "specialist"}], 2, 1000)
        root_row = service.store.job(root)
        child = service.enqueue("Review", parent_job_id=root, start_worker=False,
                                specialist_policy={"specialist_tools": [], "specialist_model": "specialist"})
        child_row = service.store.job(child)
        assert json.loads(child_row["policy_json"])["settings_binding"] == json.loads(root_row["policy_json"])["settings_binding"]
        assert service._job_settings(child_row).model == "specialist"
        current = replace(current, free_models=["new"])
        with pytest.raises(RuntimeError, match="no longer authorised"):
            service._job_settings(child_row)
        with pytest.raises(ValueError, match="configured free"):
            service.start_swarm([{"role": "Reviewer", "prompt": "Review", "model": "specialist"}], 2, 1000)
    finally:
        service.close()
        service.store.db.close()


def test_schedules_bind_at_creation_and_never_broaden_on_resume_or_fire(tmp_path, monkeypatch):
    current = Settings(provider="omniroute", model="free", mode="FREE", tool_policy="deny",
                       free_models=["free"], base_url="http://127.0.0.1:20128/v1")
    service = TaskService(current, Store(tmp_path / "schedules.sqlite3"), tmp_path, settings_provider=lambda: current)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        schedule = service.schedule("synthetic scheduled task", "every 1h", start_worker=False)
        stored = service.store.scheduled_task_policy(schedule)
        assert current.base_url not in json.dumps(stored)
        service.schedule_action(schedule, "pause")
        current = replace(current, mode="PERFORMANCE", allow_paid=True, max_cost_usd=10,
                          tool_policy="allow", free_models=["free", "other"])
        assert service.schedule_action(schedule, "resume")["changed"]
        occurrence = service._scheduled_task_policy(schedule)
        assert occurrence["mode"] == "FREE" and occurrence["tool_policy"] == "deny" and not occurrence["allow_paid"]
        assert occurrence["settings_binding"]["free_models"] == ["free"]
        service.schedule_action(schedule, "pause")
        current = replace(current, model="different")
        with pytest.raises(RuntimeError, match="configuration changed"):
            service.schedule_action(schedule, "resume")
        assert not service.store.schedule(schedule)["enabled"]
        legacy = service.store.create_schedule("legacy", "every 1h", "interval", 1)
        service.schedule_action(legacy, "pause")
        with pytest.raises(RuntimeError, match="create a new schedule"):
            service.schedule_action(legacy, "resume")
    finally:
        service.close()
        service.store.db.close()


def test_schedule_and_policy_receipt_are_atomic(tmp_path):
    store = Store(tmp_path / "atomic-schedule.sqlite3")
    service = TaskService(Settings(), store, tmp_path)
    try:
        with store.db:
            store.db.execute("CREATE TRIGGER reject_schedule_policy BEFORE INSERT ON events "
                             "WHEN NEW.kind='scheduled_task_policy_v1' "
                             "BEGIN SELECT RAISE(ABORT, 'fixture rejection'); END")
        with pytest.raises(sqlite3.IntegrityError, match="fixture rejection"):
            service.schedule("synthetic", "every 1h", start_worker=False)
        assert store.schedules() == []
        assert store.db.execute("SELECT COUNT(*) FROM events WHERE kind='scheduled_task_policy_v1'").fetchone()[0] == 0
    finally:
        service.close()
        store.db.close()
