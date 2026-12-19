import time
import os
import sqlite3
import subprocess
import sys
import threading
import pytest
from pathlib import Path

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService
from omnix.task_service import _idle_wait_timeout
from omnix.tools import ToolRegistry


def test_queued_specialist_policy_intersects_current_permissions_and_model(tmp_path: Path):
    original = Settings(provider="omniroute", base_url="http://127.0.0.1:20128/v1", mode="SMART", allow_paid=True,
                        max_cost_usd=5.0, tool_policy="ask", free_models=["first-free", "second-free"])
    current = Settings(**original.__dict__)
    service = TaskService(original, Store(tmp_path / "policy-ceiling.sqlite3"), tmp_path, settings_provider=lambda: current)
    row = {"policy_json": '{"mode":"FREE","allow_paid":false,"max_cost_usd":0,"tool_policy":"deny","specialist_model":"first-free"}'}
    try:
        # Later permissive settings cannot broaden a queued deny/FREE policy.
        current.tool_policy = "allow"
        result = service._job_settings(row)
        assert result.mode == "FREE" and result.allow_paid is False and result.tool_policy == "deny"
        assert result.model == "first-free"
        # Current revocation is applied even to a previously permitted task.
        current.free_models = ["second-free"]
        with pytest.raises(RuntimeError, match="no longer authorised"):
            service._job_settings(row)
        current.free_models = ["first-free"]
        current.tool_policy = "deny"
        permissive = {"policy_json": '{"mode":"SMART","allow_paid":true,"max_cost_usd":5,"tool_policy":"allow","specialist_model":"first-free"}'}
        current.mode = "FREE"
        result = service._job_settings(permissive)
        assert result.mode == "FREE" and not result.allow_paid and result.tool_policy == "deny"
        current.base_url = "http://127.0.0.1:19999/v1"
        with pytest.raises(RuntimeError, match="configuration changed"):
            service._job_settings(row)
    finally:
        service.close()
        service.store.db.close()


def test_saved_workforce_swarm_is_exactly_bound_for_agent_experience(monkeypatch, tmp_path: Path):
    settings = Settings(provider="omniroute", model="fixture-free", mode="FREE", free_models=["fixture-free"])
    service = TaskService(settings, Store(tmp_path / "saved-workforce-run.sqlite3"), tmp_path)
    try:
        service.start = lambda: None
        service.save_workforce("Review team", [{"role": "Reviewer", "prompt": "Review the selected evidence"}], "only the selected evidence")
        team, = service.store.workforce()
        job_id = service.start_swarm(team["tasks"], 3, 1000, team["shared_context"], False, team["id"], team["revision"])
        policy = __import__("json").loads(service.store.job(job_id)["policy_json"])
        specialist, = policy["swarm_tasks"]
        assert specialist["agent_id"] == team["tasks"][0]["agent_id"]
        assert specialist["workforce_id"] == team["id"]
        assert specialist["workforce_revision"] == team["revision"]
        with pytest.raises(ValueError, match="differs from the saved team"):
            service.start_swarm([{**team["tasks"][0], "prompt": "changed instructions"}], 3, 1000,
                                team["shared_context"], False, team["id"], team["revision"])
        with pytest.raises(ValueError, match="changed; reload"):
            service.start_swarm(team["tasks"], 3, 1000, team["shared_context"], False, team["id"], "0" * 64)
    finally:
        service.close()
        service.store.db.close()


def test_running_job_rechecks_revoked_tool_and_model_policy(monkeypatch, tmp_path: Path):
    from types import SimpleNamespace
    from omnix.routing import Route

    initial = Settings(provider="omniroute", model="first-free", mode="FREE", free_models=["first-free"], tool_policy="ask")
    current = Settings(**initial.__dict__)
    service = TaskService(initial, Store(tmp_path / "running-ceiling.sqlite3"), tmp_path, settings_provider=lambda: current)
    observations = []
    class FakeRuntime:
        def __init__(self, *args, **kwargs):
            self.tools = SimpleNamespace(policy_guard=None)
            self.router = SimpleNamespace(route_guard=None)
        def run(self, *_args):
            route = Route("omniroute", "first-free")
            observations.append((self.tools.policy_guard(), self.router.route_guard(route)))
            current.tool_policy = "deny"
            observations.append((self.tools.policy_guard(), self.router.route_guard(route)))
            current.free_models = []
            observations.append((self.tools.policy_guard(), self.router.route_guard(route)))
            return "fixture", "session"
    monkeypatch.setattr("omnix.task_service.AgentRuntime", FakeRuntime)
    row = {"prompt": "fixture", "parent_job_id": None, "policy_json": '{"mode":"FREE","allow_paid":false,"max_cost_usd":0,"tool_policy":"ask","specialist_model":"first-free"}'}
    try:
        assert service._run_omnix_job(row, threading.Event(), "fixture") == ("fixture", "session")
        assert observations == [(True, True), (False, True), (False, False)]
    finally:
        service.close()
        service.store.db.close()


def test_background_task_cannot_inherit_chatgpt_plan_confirmation(monkeypatch, tmp_path: Path):
    from types import SimpleNamespace

    settings = Settings(provider="chatgpt", model="fixture", mode="SMART", allow_paid=True, max_cost_usd=1.0)
    service = TaskService(settings, Store(tmp_path / "plan-consent.sqlite3"), tmp_path)
    authorizations = []

    class FakeRuntime:
        def __init__(self, *_args, **kwargs):
            authorizations.append(kwargs.get("plan_usage_authorized", False))
            self.tools = SimpleNamespace(policy_guard=None)
            self.router = SimpleNamespace(route_guard=None)
            self.last_task_id = "fixture-task"

        def run(self, *_args):
            return "synthetic result", None

    monkeypatch.setattr("omnix.task_service.AgentRuntime", FakeRuntime)
    row = {
        "prompt": "synthetic background task",
        "parent_job_id": None,
        "session_id": None,
        "policy_json": '{"mode":"SMART","allow_paid":true,"max_cost_usd":1,"tool_policy":"ask"}',
    }
    try:
        result = service._run_omnix_job(row, threading.Event(), "fixture-job")
        assert result == ("synthetic result", None)
        assert authorizations == [False]
    finally:
        service.close()
        service.store.db.close()


def test_task_approval_forwards_deadline_and_supports_legacy_callbacks(tmp_path: Path):
    seen = []
    service = TaskService(Settings(), Store(tmp_path / "approval.sqlite3"), tmp_path,
                          cancellable_approver=lambda action, cancel, deadline=None: seen.append(deadline) or True)
    try:
        deadline = time.monotonic() + 10
        assert service._approve("fixture", threading.Event(), deadline)
        assert seen == [deadline]
        service.cancellable_approver = lambda action, cancel: True
        assert service._approve("fixture", threading.Event(), deadline)
    finally:
        service.close()
        service.store.db.close()


def wait_for(service, job_id, state, timeout=10):
    observer = Store(service.store.path)
    try:
        end = time.monotonic() + timeout
        while True:
            row = observer.job(job_id)
            if row and row["state"] == state:
                return row
            if time.monotonic() >= end:
                raise AssertionError(row)
            time.sleep(.05)
    finally:
        observer.db.close()


def test_persistent_one_shot_schedule_and_restart_recovery(tmp_path: Path):
    db = tmp_path / "tasks.sqlite3"
    service = TaskService(Settings(), Store(db), tmp_path, executor=lambda prompt, session: "done:" + prompt)
    schedule = service.schedule("scheduled work", "every 0.1s")
    end = time.time() + 4
    job = None
    while time.time() < end and job is None:
        rows = service.store.jobs()
        if rows:
            job = wait_for(service, rows[0]["id"], "completed")
        else:
            time.sleep(.05)
    assert job is not None
    assert job["result"] == "done:scheduled work"
    with service.store._lock:
        assert service.store.db.execute("SELECT enabled FROM schedules WHERE id=?", (schedule,)).fetchone()[0] == 1
    service.close()
    recovered = TaskService(Settings(), Store(db), tmp_path, executor=lambda prompt, session: "recovered")
    orphan = recovered.store.create_job("after crash")
    with recovered.store._lock:
        recovered.store.db.execute("UPDATE jobs SET state='running' WHERE id=?", (orphan,)); recovered.store.db.commit()
    recovered.close()
    after = TaskService(Settings(), Store(db), tmp_path, executor=lambda prompt, session: "recovered")
    after.start()
    assert wait_for(after, orphan, "completed")["result"] == "recovered"
    after.close()


def test_schedule_pause_resume_and_delete_preserve_queue_authority(tmp_path: Path):
    store = Store(tmp_path / "schedule-controls.sqlite3")
    service = TaskService(Settings(), store, tmp_path, executor=lambda prompt, session: "done")
    try:
        schedule_id = service.schedule("synthetic recurring task", "every 1h", start_worker=False)
        listed = service.schedules()
        assert len(listed) == 1 and listed[0]["id"] == schedule_id
        assert listed[0]["enabled"] is True and listed[0]["prompt_preview"] == "synthetic recurring task"
        assert listed[0]["prompt_length"] == len("synthetic recurring task") and "prompt" not in listed[0]

        assert service.schedule_action(schedule_id, "pause")["changed"] is True
        paused = store.schedule(schedule_id)
        assert paused and paused["enabled"] == 0
        now = time.time() + 7200
        assert store.due_schedules(now) == []
        # A row fetched before the pause cannot be claimed after it.
        assert store.claim_due_schedule(schedule_id, now, now + 3600) is False

        resumed = service.schedule_action(schedule_id, "resume")
        assert resumed["state"] == "enabled" and resumed["changed"] is True
        enabled = store.schedule(schedule_id)
        assert enabled and enabled["enabled"] == 1 and time.time() < enabled["next_run_at"] <= time.time() + 3600
        assert service.schedule_action(schedule_id, "resume")["changed"] is False
        assert service.schedule_action(schedule_id, "delete")["changed"] is True
        assert store.schedule(schedule_id) is None
    finally:
        service.close()
        store.db.close()


def test_due_task_schedule_claim_and_job_insert_are_atomic_and_recoverable(tmp_path: Path):
    db = tmp_path / "atomic-schedule-claim.sqlite3"
    store = Store(db)
    schedule_id = store.create_schedule("durable synthetic occurrence", "every 1h", "interval", time.time() - 5)
    now = time.time()
    policy = {"mode": "FREE", "allow_paid": False, "max_cost_usd": 0, "tool_policy": "deny"}
    job_id = store.claim_task_schedule(schedule_id, now, now + 3600, "durable synthetic occurrence", policy)
    assert job_id
    assert store.claim_task_schedule(schedule_id, now, now + 3600, "durable synthetic occurrence", policy) is None
    assert store.job(job_id)["state"] == "queued"
    assert store.job(job_id)["schedule_id"] == schedule_id
    store.db.close()

    resumed_store = Store(db)
    service = TaskService(Settings(), resumed_store, tmp_path, executor=lambda prompt, session: "recovered:" + prompt)
    service.start()
    try:
        assert wait_for(service, job_id, "completed")["result"] == "recovered:durable synthetic occurrence"
    finally:
        service.close()
        resumed_store.db.close()


def test_due_workflow_schedule_records_run_atomically_and_marks_restart_for_review(tmp_path: Path):
    db = tmp_path / "workflow-schedule-claim.sqlite3"
    store = Store(db)
    workflow_id = store.save_workflow("synthetic workflow", {"nodes": []})
    schedule_id = store.create_schedule("workflow:" + workflow_id, "every 1h", "interval", time.time() - 5, workflow_id)
    now = time.time()
    run_id = store.claim_workflow_schedule(schedule_id, workflow_id, now, now + 3600)
    assert run_id
    assert store.claim_workflow_schedule(schedule_id, workflow_id, now, now + 3600) is None
    assert store.workflow_runs(workflow_id)[0]["id"] == run_id
    assert store.workflow_runs(workflow_id)[0]["state"] == "running"
    store.db.close()

    recovered_store = Store(db)
    recovered = TaskService(Settings(), recovered_store, tmp_path)
    try:
        run = recovered_store.workflow_runs(workflow_id)[0]
        assert run["id"] == run_id and run["state"] == "failed"
        assert "review before rerunning" in run["error"]
    finally:
        recovered.close()
        recovered_store.db.close()


def test_elapsed_one_time_schedule_cannot_be_resumed(tmp_path: Path):
    store = Store(tmp_path / "expired-schedule.sqlite3")
    service = TaskService(Settings(), store, tmp_path)
    try:
        schedule_id = store.create_schedule("synthetic", "2000-01-01T00:00:00Z", "once", 1)
        store.set_schedule_enabled(schedule_id, False)
        with pytest.raises(ValueError, match="has elapsed"):
            service.schedule_action(schedule_id, "resume")
    finally:
        service.close()
        store.db.close()


def test_worker_idle_wait_tracks_next_schedule_without_fast_polling():
    assert _idle_wait_timeout(None, 1000) == 30.0
    assert _idle_wait_timeout(1100, 1000) == 30.0
    assert _idle_wait_timeout(1002, 1000) == 2.0
    assert _idle_wait_timeout(999, 1000) == 0.05
    with pytest.raises(ValueError, match="must be positive"):
        _idle_wait_timeout(None, 1000, 0)


def test_identical_specialist_assignments_are_rejected_before_inference():
    assignment = {"role": "Research", "prompt": "Compare provider capabilities", "model": "free-model", "allowed_tools": ["search_text"]}
    TaskService._validate_specialists([assignment], "shared notes")
    duplicate = {**assignment, "role": "research", "allowed_tools": ["search_text"]}
    with pytest.raises(ValueError, match="duplicate specialist assignment"):
        TaskService._validate_specialists([assignment, duplicate], "shared notes")
    # An explicit different model or task remains available for a genuine comparison.
    TaskService._validate_specialists([assignment, {**duplicate, "model": "other-free-model"}], "shared notes")


def test_second_service_does_not_recover_live_workers(tmp_path: Path):
    path = tmp_path / "owned-queue.sqlite3"
    started, release, second_started = threading.Event(), threading.Event(), threading.Event()

    def first_executor(_prompt, _session):
        started.set()
        assert release.wait(5)
        return "first"

    def second_executor(_prompt, _session):
        second_started.set()
        return "second"

    first = TaskService(Settings(), Store(path), tmp_path, executor=first_executor)
    second = None
    try:
        job = first.enqueue("first job")
        assert started.wait(5)
        second = TaskService(Settings(), Store(path), tmp_path, executor=second_executor)
        second.start()
        assert not second_started.wait(0.5)
        assert second.store.job(job)["state"] == "running"
        release.set()
        assert wait_for(first, job, "completed")["result"] == "first"
        first.close()
        other = second.enqueue("second job")
        assert wait_for(second, other, "completed")["result"] == "second"
    finally:
        release.set()
        first.close()
        if second:
            second.close()


def test_idle_service_does_not_block_another_worker(tmp_path: Path):
    path = tmp_path / "idle-owner.sqlite3"
    idle = TaskService(Settings(), Store(path), tmp_path)
    worker = TaskService(Settings(), Store(path), tmp_path, executor=lambda *_: "done")
    try:
        job = worker.enqueue("fixture")
        assert wait_for(worker, job, "completed")["result"] == "done"
    finally:
        worker.close()
        idle.close()


def test_failed_queue_lock_acquisition_closes_handle(tmp_path: Path, monkeypatch):
    closed = []

    class FailedLock:
        def __init__(self, _path): pass
        def acquire(self): raise OSError("fixture lock failure")
        def close(self): closed.append(True)

    store = Store(tmp_path / "failed-lock.sqlite3")
    monkeypatch.setattr("omnix.task_service.WorkerLock", FailedLock)
    try:
        with pytest.raises(OSError, match="fixture lock failure"):
            TaskService(Settings(), store, tmp_path)
        assert closed == [True]
    finally:
        store.db.close()


def test_queue_only_handoff_does_not_start_foreground_worker(tmp_path: Path, monkeypatch):
    path = tmp_path / "handoff.sqlite3"
    foreground = TaskService(Settings(), Store(path), tmp_path)
    monkeypatch.setattr(foreground, "start", lambda: pytest.fail("foreground worker started"))
    try:
        job = foreground.enqueue("fixture", start_worker=False)
        assert foreground.store.job(job)["state"] == "queued"
    finally:
        foreground.close()
    worker = TaskService(Settings(), Store(path), tmp_path, executor=lambda *_: "done")
    try:
        worker.start()
        assert wait_for(worker, job, "completed")["result"] == "done"
    finally:
        worker.close()


def test_delegated_children_are_isolated_and_aggregate_status(tmp_path: Path):
    db = tmp_path / "delegation.sqlite3"
    service = TaskService(Settings(), Store(db), tmp_path, executor=lambda prompt, session: prompt.upper(), max_workers=2)
    parent = service.enqueue("parent")
    children = service.delegate(parent, [{"role": "researcher", "prompt": "one"}, {"role": "tester", "prompt": "two"}])
    assert all(wait_for(service, child, "completed")["result"] in {"ONE", "TWO"} for child in children)
    rows = service.store.delegations(parent)
    assert {row["role"] for row in rows} == {"researcher", "tester"}
    assert {row["state"] for row in rows} == {"completed"}
    service.close()


def test_delegation_is_persisted_before_worker_starts(tmp_path: Path, monkeypatch):
    store = Store(tmp_path / "atomic-delegation.sqlite3")
    service = TaskService(Settings(), store, tmp_path)
    parent = store.create_job("parent")
    observed = []

    def inspect_on_start():
        observed.extend(store.delegations(parent))

    monkeypatch.setattr(service, "start", inspect_on_start)
    try:
        child, = service.delegate(parent, [{"role": "researcher", "prompt": "work"}])
        assert [(row["child_job_id"], row["role"]) for row in observed] == [(child, "researcher")]
        assert store.job(child)["state"] == "queued"
    finally:
        service.close()
        store.db.close()


def test_delegation_insert_failure_rolls_back_job(tmp_path: Path):
    store = Store(tmp_path / "rollback-delegation.sqlite3")
    try:
        parent = store.create_job("parent")
        with store._lock:
            store.db.execute("CREATE TRIGGER reject_delegation BEFORE INSERT ON delegations BEGIN SELECT RAISE(ABORT, 'fixture failure'); END")
            store.db.commit()
        with pytest.raises(sqlite3.IntegrityError, match="fixture failure"):
            store.create_job("child", parent_job_id=parent, delegation_role="researcher")
        assert [row["id"] for row in store.jobs()] == [parent]
        assert store.delegations(parent) == []
    finally:
        store.db.close()


@pytest.mark.parametrize("claimed", [False, True])
def test_cancelled_delegation_cannot_be_overwritten_by_late_completion(tmp_path: Path, claimed):
    store = Store(tmp_path / "cancel-delegation.sqlite3")
    try:
        parent = store.create_job("parent")
        child = store.create_job("child", parent_job_id=parent, delegation_role="researcher")
        if claimed:
            assert store.claim_job(child)
        store.cancel_job(child)
        assert not store.finish_running_job(child, "completed", result="late result")
        assert store.job(child)["state"] == "cancelled"
        delegation, = store.delegations(parent)
        assert delegation["state"] == "cancelled"
        assert delegation["result"] is None
    finally:
        store.db.close()


def test_late_worker_result_does_not_reverse_child_cancellation(tmp_path: Path):
    started, release, finished = threading.Event(), threading.Event(), threading.Event()

    def execute(_prompt, _session):
        started.set()
        assert release.wait(5)
        finished.set()
        return "late result"

    store = Store(tmp_path / "cancel-running-child.sqlite3")
    service = TaskService(Settings(), store, tmp_path, executor=execute)
    parent = store.create_job("parent")
    try:
        child, = service.delegate(parent, [{"role": "researcher", "prompt": "work"}])
        assert started.wait(5)
        service.cancel(child)
        release.set()
        assert finished.wait(5)
        service.close()
        assert store.job(child)["state"] == "cancelled"
        delegation, = store.delegations(parent)
        assert delegation["state"] == "cancelled"
        assert delegation["result"] is None
    finally:
        release.set()
        service.close()
        store.db.close()


@pytest.mark.parametrize("child_finished", [False, True])
def test_aggregate_does_not_revive_cancelled_parent(tmp_path: Path, child_finished):
    store = Store(tmp_path / "cancelled-parent.sqlite3")
    service = TaskService(Settings(), store, tmp_path)
    try:
        parent = store.create_job("parent")
        child = store.create_job("child", parent_job_id=parent, delegation_role="researcher")
        if child_finished:
            assert store.claim_job(child)
            assert store.finish_running_job(child, "completed", result="done")
        service.cancel(parent)
        assert service.aggregate(parent)["state"] == "cancelled"
        assert store.job(parent)["state"] == "cancelled"
    finally:
        service.close()
        store.db.close()


def test_parent_cancellation_during_aggregation_wins(tmp_path: Path, monkeypatch):
    store = Store(tmp_path / "aggregate-race.sqlite3")
    service = TaskService(Settings(), store, tmp_path)
    try:
        parent = store.create_job("parent")
        child = store.create_job("child", parent_job_id=parent, delegation_role="researcher")
        assert store.claim_job(child)
        assert store.finish_running_job(child, "completed", result="done")
        finish = store.finish_job

        def cancel_before_finish(*args, **kwargs):
            store.cancel_job(parent)
            return finish(*args, **kwargs)

        monkeypatch.setattr(store, "finish_job", cancel_before_finish)
        assert service.aggregate(parent)["state"] == "cancelled"
        assert store.job(parent)["state"] == "cancelled"
    finally:
        service.close()
        store.db.close()


def test_cancelling_parent_cascades_to_active_descendants_only(tmp_path: Path):
    store = Store(tmp_path / "cancel-tree.sqlite3")
    service = TaskService(Settings(), store, tmp_path)
    try:
        parent = store.create_job("parent")
        child = store.create_job("child", parent_job_id=parent, delegation_role="researcher")
        grandchild = store.create_job("grandchild", parent_job_id=child, delegation_role="reviewer")
        unrelated = store.create_job("unrelated")
        assert store.claim_job(child)
        service.cancel(parent)
        for ident in (parent, child, grandchild):
            assert store.job(ident)["state"] == "cancelled"
            assert service._cancel[ident].is_set()
        assert store.job(unrelated)["state"] == "queued"
        assert store.delegations(parent)[0]["state"] == "cancelled"
        assert store.delegations(child)[0]["state"] == "cancelled"
    finally:
        service.close()
        store.db.close()


def test_runtime_delegation_cannot_start_after_parent_cancellation(tmp_path: Path):
    store = Store(tmp_path / "cancel-before-delegate.sqlite3")
    try:
        parent = store.create_job("parent")
        assert store.claim_job(parent)
        store.cancel_job(parent)
        with pytest.raises(RuntimeError, match="no longer running"):
            store.create_job("child", parent_job_id=parent, delegation_role="researcher", require_running_parent=True)
        assert store.delegations(parent) == []
        assert [row["id"] for row in store.jobs()] == [parent]
    finally:
        store.db.close()


def test_worker_observes_cancellation_from_another_store(tmp_path: Path):
    started, observed = threading.Event(), threading.Event()
    path = tmp_path / "external-cancel.sqlite3"
    store = Store(path)
    service = TaskService(Settings(), store, tmp_path)

    def run_fixture(_row, cancel, _job_id):
        started.set()
        if cancel.wait(5):
            observed.set()
        return "late result", None

    service._run_omnix_job = run_fixture
    try:
        job = service.enqueue("fixture")
        assert started.wait(5)
        other = Store(path)
        try:
            other.cancel_job(job)
        finally:
            other.db.close()
        assert observed.wait(5)
        service.close()
        assert store.job(job)["state"] == "cancelled"
    finally:
        service.close()
        store.db.close()


@pytest.mark.skipif(os.environ.get("OMNIX_RUN_PROVIDER_PROCESS_TESTS") != "1", reason="real process test runs in hosted CI")
def test_worker_observes_cancellation_from_another_process(tmp_path: Path):
    started, observed = threading.Event(), threading.Event()
    path = tmp_path / "process-cancel.sqlite3"
    store = Store(path)
    service = TaskService(Settings(), store, tmp_path)

    def run_fixture(_row, cancel, _job_id):
        started.set()
        if cancel.wait(10):
            observed.set()
        return "late result", None

    service._run_omnix_job = run_fixture
    try:
        job = service.enqueue("fixture")
        assert started.wait(5)
        code = "from pathlib import Path; from omnix.store import Store; import sys; s=Store(Path(sys.argv[1])); s.cancel_job(sys.argv[2]); s.db.close()"
        subprocess.run([sys.executable, "-c", code, str(path), job], check=True, timeout=15)
        assert observed.wait(10)
        service.close()
        assert store.job(job)["state"] == "cancelled"
    finally:
        service.close()
        store.db.close()


def test_cancellation_is_persistent(tmp_path: Path):
    db = tmp_path / "cancel.sqlite3"
    service = TaskService(Settings(), Store(db), tmp_path, executor=lambda prompt, session: "never")
    job = service.enqueue("cancel me")
    service.cancel(job)
    assert service.store.job(job)["state"] == "cancelled"
    service.close()


def test_cancelling_unknown_job_does_not_allocate_signal(tmp_path: Path):
    store = Store(tmp_path / "unknown-cancel.sqlite3")
    service = TaskService(Settings(), store, tmp_path)
    try:
        assert not service.cancel("missing")
        assert "missing" not in service._cancel
    finally:
        service.close()
        store.db.close()


def test_durable_worker_reclaims_queue_after_host_restart(tmp_path: Path):
    db = tmp_path / "worker.sqlite3"
    first = TaskService(Settings(), Store(db), tmp_path, executor=lambda prompt, session: "host-one")
    job = first.store.create_job("queued work")
    first.close()
    second = TaskService(Settings(), Store(db), tmp_path, executor=lambda prompt, session: "host-two")
    second.run_worker_forever(idle_seconds=.2)
    assert Store(db).job(job)["state"] == "completed"
    assert Store(db).job(job)["result"] == "host-two"


def test_delegation_inherits_policy_and_aggregates_results(tmp_path: Path):
    db = tmp_path / "aggregate.sqlite3"
    settings = Settings(mode="FREE", allow_paid=False, max_cost_usd=0.0, tool_policy="deny")
    service = TaskService(settings, Store(db), tmp_path, executor=lambda prompt, session: "tool-result:" + prompt)
    parent = service.store.create_job("parent", policy={"mode": "FREE", "allow_paid": False, "max_cost_usd": 0.0, "tool_policy": "deny"})
    with service.store._lock:
        service.store.db.execute("UPDATE jobs SET state='running' WHERE id=?", (parent,)); service.store.db.commit()
    children = service.delegate(parent, [{"role": "research", "prompt": "approved read"}, {"role": "verify", "prompt": "verify"}])
    for child in children:
        wait_for(service, child, "completed")
        assert service.store.job(child)["policy_json"] == '{"allow_paid": false, "max_cost_usd": 0.0, "mode": "FREE", "tool_policy": "deny"}'
    result = service.aggregate(parent)
    assert result["state"] == "completed"
    assert service.store.job(parent)["state"] == "completed"
    service.close()


def test_end_to_end_schedule_background_delegate_tool_restart(tmp_path: Path):
    db = tmp_path / "e2e.sqlite3"
    workspace = tmp_path / "workspace"; workspace.mkdir()
    tools = ToolRegistry(workspace, approver=lambda _: True)

    def execute(prompt, session):
        if prompt == "approved tool":
            return tools.call("write_file", {"path": "result.txt", "content": "completed"})
        return "delegated:" + prompt

    service = TaskService(Settings(mode="FREE", allow_paid=False), Store(db), workspace, executor=execute)
    schedule = service.schedule("approved tool", "every 0.1s")
    end = time.time() + 4
    scheduled = None
    while time.time() < end and scheduled is None:
        rows = service.store.jobs()
        if rows:
            scheduled = wait_for(service, rows[0]["id"], "completed")
        else:
            time.sleep(.05)
    assert scheduled and (workspace / "result.txt").read_text() == "completed"
    parent = service.store.create_job("parent", policy={"mode": "FREE", "allow_paid": False, "max_cost_usd": 0.0, "tool_policy": "ask"})
    with service.store._lock:
        service.store.db.execute("UPDATE jobs SET state='running' WHERE id=?", (parent,)); service.store.db.commit()
    child = service.delegate(parent, [{"role": "specialist", "prompt": "analysis"}])[0]
    wait_for(service, child, "completed")
    assert service.aggregate(parent)["state"] == "completed"
    service.close()
    restarted = Store(db)
    assert restarted.job(parent)["state"] == "completed"
    assert restarted.delegations(parent)[0]["state"] == "completed"


def test_native_runtime_executes_delegated_child(monkeypatch, tmp_path: Path):
    db = tmp_path / "native-child.sqlite3"
    service = TaskService(Settings(mode="FREE", allow_paid=False, max_cost_usd=0.0), Store(db), tmp_path, max_workers=1)
    service._run_omnix_job = lambda row, cancel, job_id: ("native child verified", None)
    parent = service.store.create_job("parent", policy={"mode": "FREE", "allow_paid": False,
                                                         "max_cost_usd": 0.0, "tool_policy": "deny"})
    child = service.delegate(parent, [{"role": "specialist", "prompt": "child task"}])[0]
    assert wait_for(service, child, "completed")["result"] == "native child verified"
    assert service.store.delegations(parent)[0]["state"] == "completed"
    service.close()


def test_one_worker_can_run_a_waiting_parents_child(tmp_path: Path):
    store = Store(tmp_path / "one-worker-delegation.sqlite3")
    service = TaskService(Settings(), store, tmp_path, max_workers=1)

    def run_fixture(row, cancel, job_id):
        if row["parent_job_id"]:
            return "child result", None
        return service._delegate_for_job(job_id, cancel, "child"), None

    service._run_omnix_job = run_fixture
    try:
        parent = service.enqueue("parent")
        result = wait_for(service, parent, "completed", timeout=8)
        assert "child result" in result["result"]
        delegation, = store.delegations(parent)
        assert delegation["state"] == "completed"
    finally:
        service.close()
        store.db.close()


def test_durable_priority_is_checked_when_a_worker_slot_opens(tmp_path: Path):
    store = Store(tmp_path / "priority-at-dispatch.sqlite3")
    first_started, release = threading.Event(), threading.Event()
    order: list[str] = []

    def execute(prompt: str, _session: str | None) -> str:
        order.append(prompt)
        if prompt == "first":
            first_started.set()
            assert release.wait(8)
        return prompt

    service = TaskService(Settings(), store, tmp_path, executor=execute, max_workers=1)
    try:
        store.create_job("first")
        for index in range(6):
            store.create_job(f"low-{index}")
        service.start()
        assert first_started.wait(5)
        with service._inflight_lock:
            assert len(service._inflight) == 1
        high = store.create_job("high")
        with store._lock, store.db:
            store.db.execute("UPDATE jobs SET priority=2 WHERE id=?", (high,))
        service._wake.set()
        release.set()
        assert wait_for(service, high, "completed", timeout=8)["result"] == "high"
        assert order[:2] == ["first", "high"]
    finally:
        release.set()
        service.close()
        store.db.close()


def test_shutdown_keeps_queue_lock_until_delegated_helper_exits(tmp_path: Path):
    path = tmp_path / "shutdown-helper.sqlite3"
    started, release, second_started = threading.Event(), threading.Event(), threading.Event()
    first = TaskService(Settings(), Store(path), tmp_path, max_workers=1)

    def run_fixture(row, cancel, job_id):
        if row["parent_job_id"]:
            started.set()
            assert release.wait(8)
            return "child result", None
        return first._delegate_for_job(job_id, cancel, "child"), None

    first._run_omnix_job = run_fixture
    second = None
    closer = None
    try:
        first.enqueue("parent")
        assert started.wait(5)
        second = TaskService(Settings(), Store(path), tmp_path,
                             executor=lambda *_: second_started.set() or "done")
        other = second.enqueue("other")
        closer = threading.Thread(target=first.close)
        closer.start()
        assert not second_started.wait(0.5)
        release.set()
        closer.join(8)
        assert not closer.is_alive()
        assert wait_for(second, other, "completed")["result"] == "done"
    finally:
        release.set()
        if closer:
            closer.join(8)
        first.close()
        if second:
            second.close()


def test_delegation_depth_is_bounded(tmp_path: Path):
    store = Store(tmp_path / "delegation-depth.sqlite3")
    service = TaskService(Settings(), store, tmp_path)
    try:
        parent = store.create_job("root")
        for _ in range(4):
            parent = store.create_job("child", parent_job_id=parent, delegation_role="specialist")
        with pytest.raises(RuntimeError, match="depth limit"):
            service._delegate_for_job(parent, threading.Event(), "too deep")
    finally:
        service.close()
        store.db.close()


def test_native_background_job_uses_same_runtime(monkeypatch, tmp_path: Path):
    service = TaskService(Settings(), Store(tmp_path / "native-job.sqlite3"), tmp_path, max_workers=1)
    service._run_omnix_job = lambda row, cancel, job_id: ("native result", None)
    job = service.enqueue("background task")
    assert wait_for(service, job, "completed")["result"] == "native result"
    service.close()


def test_job_worker_closes_its_connection(monkeypatch, tmp_path: Path):
    service = TaskService(Settings(), Store(tmp_path / "closed.sqlite3"), tmp_path, executor=lambda *_: "done")
    job = service.store.create_job("task")
    opened = []

    class TrackedStore(Store):
        def __init__(self, path):
            super().__init__(path)
            opened.append(self)

    monkeypatch.setattr("omnix.task_service.Store", TrackedStore)
    service._run(job)
    assert service.store.job(job)["state"] == "completed"
    assert job not in service._cancel
    assert len(opened) == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        opened[0].db.execute("SELECT 1")
    service.close()


def test_workflow_cancellation_removes_pending_approval(tmp_path: Path):
    from omnix.desktop_server import ApprovalManager
    manager = ApprovalManager()
    store = Store(tmp_path / "workflow-cancel.sqlite3")
    workflow = store.save_workflow("approval", {"nodes": [{"id": "confirm", "action": "approval"}]})
    service = TaskService(Settings(), store, tmp_path,
                          cancellable_approver=lambda action, event: manager.request(action, timeout=5, cancel_event=event))
    run_id = service.start_workflow(workflow)
    try:
        deadline = time.monotonic() + 3
        while not manager.list() and time.monotonic() < deadline:
            time.sleep(.01)
        assert manager.list()
        service.cancel_workflow(run_id)
        deadline = time.monotonic() + 2
        while manager.list() and time.monotonic() < deadline:
            time.sleep(.01)
        assert manager.list() == []
        assert store.workflow_runs(workflow)[0]["state"] == "cancelled"
    finally:
        service.close()


def test_shutdown_cancels_pending_workflow_approval(tmp_path: Path):
    from omnix.desktop_server import ApprovalManager
    manager = ApprovalManager()
    store = Store(tmp_path / "workflow-shutdown.sqlite3")
    workflow = store.save_workflow("approval", {"nodes": [{"id": "confirm", "action": "approval"}]})
    service = TaskService(Settings(), store, tmp_path,
                          cancellable_approver=lambda action, event: manager.request(action, timeout=5, cancel_event=event))
    service.start_workflow(workflow)
    try:
        deadline = time.monotonic() + 3
        while not manager.list() and time.monotonic() < deadline:
            time.sleep(.01)
        assert manager.list()
    finally:
        started = time.monotonic()
        service.close()
    assert time.monotonic() - started < 2
    assert manager.list() == []
    assert store.workflow_runs(workflow)[0]["state"] == "cancelled"


def test_job_claimed_after_shutdown_does_not_execute(tmp_path: Path):
    actions = []
    store = Store(tmp_path / "shutdown-race.sqlite3")
    service = TaskService(Settings(), store, tmp_path, executor=lambda *_: actions.append("ran"))
    job = store.create_job("task")
    service._stop.set()
    service._run(job)
    assert actions == []
    assert store.job(job)["state"] == "cancelled"
    service.close()


def test_worker_submit_race_during_shutdown_preserves_queued_job(monkeypatch, tmp_path: Path):
    store = Store(tmp_path / "submit-race.sqlite3")
    service = TaskService(Settings(), store, tmp_path)
    job = store.create_job("task")

    def reject_submission(*_args):
        service._stop.set()
        raise RuntimeError("executor is shutting down")

    monkeypatch.setattr(service._pool, "submit", reject_submission)
    service._loop()
    assert store.job(job)["state"] == "queued"
    assert job not in service._inflight
    service.close()


def test_native_queued_job_cancellation_reaches_terminal_state(tmp_path: Path):
    service = TaskService(Settings(), Store(tmp_path / "native-cancel.sqlite3"), tmp_path, max_workers=1)
    job = service.enqueue("cancel before claim")
    service.cancel(job)
    assert wait_for(service, job, "cancelled")["state"] == "cancelled"
    service.close()




def test_saved_workflow_executes_through_task_service_and_records_run(monkeypatch, tmp_path: Path):
    class FakeRuntime:
        def __init__(self, *args, **kwargs):
            pass

        def run(self, prompt, session):
            return "completed:" + prompt, "session"

    monkeypatch.setattr("omnix.task_service.AgentRuntime", FakeRuntime)
    db = tmp_path / "workflow.sqlite3"
    store = Store(db)
    workflow_id = store.save_workflow("fixture", {"nodes": [{"id": "step-1", "action": "agent", "prompt": "hello"}]})
    service = TaskService(Settings(mode="FREE", allow_paid=False, max_cost_usd=0.0), store, tmp_path, approver=lambda _: True)
    result = service.run_workflow(workflow_id)
    assert result["state"] == "completed"
    assert result["result"]["step-1"] == "completed:hello"
    assert store.workflow_runs(workflow_id)[0]["state"] == "completed"
    service.close()


def test_completed_task_drafts_reviewable_workflow_and_executes_only_after_save(monkeypatch, tmp_path: Path):
    calls = []
    class FakeRuntime:
        def __init__(self, *args, **kwargs):
            pass
        def run(self, prompt, session):
            calls.append(prompt)
            return "synthetic result", "session"

    monkeypatch.setattr("omnix.task_service.AgentRuntime", FakeRuntime)
    store = Store(tmp_path / "draft.sqlite3")
    service = TaskService(Settings(mode="FREE", allow_paid=False, max_cost_usd=0.0), store, tmp_path)
    try:
        ident = store.create_job("Summarise a synthetic document")
        with pytest.raises(ValueError, match="completed standalone"):
            service.workflow_draft_from_task(ident)
        store.finish_job(ident, "completed", result="private task result")
        draft = service.workflow_draft_from_task(ident, ["trim", "uppercase"])
        assert "private task result" not in str(draft)
        assert draft["definition"]["nodes"][0]["payload"]["prompt"] == "Summarise a synthetic document"
        assert store.workflows() == [] and calls == []
        assert service.preview_workflow(draft["definition"])["stages"] == [["step-1"], ["step-2"], ["step-3"]]
        workflow_id = store.save_workflow(draft["name"], draft["definition"])
        result = service.run_workflow(workflow_id)
        assert result["result"]["step-1"] == "synthetic result"
        assert result["result"]["step-2"] == "synthetic result"
        assert result["result"]["step-3"] == "SYNTHETIC RESULT"
        assert calls == ["Summarise a synthetic document"]
        assert store.workflow_runs(workflow_id)[0]["state"] == "completed"
        child = store.create_job("child", parent_job_id=ident)
        store.finish_job(child, "completed")
        with pytest.raises(ValueError, match="completed standalone"):
            service.workflow_draft_from_task(child)
        with pytest.raises(ValueError):
            service.workflow_draft_from_task("missing")
        for invalid in (["execute"], ["trim"] * 5, "trim", [None]):
            with pytest.raises(ValueError, match="transforms"):
                service.workflow_draft_from_task(ident, invalid)
    finally:
        service.close()
        store.db.close()


def test_natural_language_workflow_draft_is_bounded_sequential_and_inert(tmp_path: Path):
    store = Store(tmp_path / "instruction-draft.sqlite3")
    service = TaskService(Settings(mode="FREE", allow_paid=False, max_cost_usd=0.0), store, tmp_path)
    try:
        draft = service.workflow_draft_from_description("1. Review the brief\n- Draft a status update")
        nodes = draft["definition"]["nodes"]
        assert draft["name"] == "Instruction workflow draft"
        assert [node["payload"]["prompt"] for node in nodes] == ["Review the brief", "Draft a status update"]
        assert nodes[0]["depends_on"] == [] and nodes[1]["depends_on"] == ["step-1"]
        assert service.preview_workflow(draft["definition"])["stages"] == [["step-1"], ["step-2"]]
        assert store.workflows() == [] and store.db.execute("SELECT COUNT(*) FROM workflow_runs").fetchone()[0] == 0
        for invalid in ("", "\n  \n", "\n".join(f"Step {i}" for i in range(13)), "x" * 3001, "x" * 10001):
            with pytest.raises(ValueError):
                service.workflow_draft_from_description(invalid)
    finally:
        service.close()
        store.db.close()
