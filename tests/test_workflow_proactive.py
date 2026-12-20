"""Workflow failure suggestions are future-only, local and revision-bound."""
import json
import sqlite3

import pytest

from omnix.proactive_assistance import proactive_request
from omnix.store import Store
from omnix.workflow_proactive import workflow_revision, WorkflowRunAlreadyBound


@pytest.fixture
def store(tmp_path):
    instance = Store(tmp_path / "workflow-proactive.sqlite3")
    try:
        yield instance
    finally:
        instance.db.close()


def workflow(store):
    definition = {"nodes": [{"id": "step", "action": "agent", "payload": {"prompt": "Private workflow prompt"}}]}
    return store.save_workflow("Private workflow title", definition), definition


def run(store, ident, definition, state="failed"):
    run_id = store.start_workflow_run(ident)
    store.bind_workflow_run_revision(run_id, ident, workflow_revision(definition))
    assert store.finish_workflow_run(run_id, state, result={"private": "Private result"}, error="Private failure details")
    return run_id


def call(store, action, **fields):
    return proactive_request(store, {"action": "workflow_" + action, **fields})


def test_separate_future_consent_dismiss_restore_and_private_projection(store):
    ident, definition = workflow(store)
    old = run(store, ident, definition)
    assert call(store, "list") == {"enabled": False, "suggestions": [], "next_before": None}
    proactive_request(store, {"action": "consent", "enabled": True})
    assert not call(store, "list")["suggestions"]
    call(store, "consent", enabled=True)
    assert not call(store, "list")["suggestions"]
    latest = run(store, ident, definition)
    result = call(store, "list", before=None)
    suggestion, = result["suggestions"]
    assert suggestion["run_id"] == latest != old and suggestion["workflow_id"] == ident
    assert suggestion["revision"] == workflow_revision(definition)
    assert "Private" not in json.dumps(result)
    event = store.db.execute("SELECT detail FROM events WHERE task_id=? AND kind='workflow_run_failed'", (latest,)).fetchone()
    assert event["detail"] == "failed"
    before = [dict(row) for row in store.db.execute("SELECT * FROM workflow_runs ORDER BY created")]
    assert call(store, "review", event_id=suggestion["event_id"])["suggestion"] == suggestion
    assert not call(store, "dismiss", event_id=suggestion["event_id"])["suggestions"]
    assert call(store, "dismissed")["suggestions"] == [suggestion]
    assert call(store, "restore", event_id=suggestion["event_id"])["suggestions"] == [suggestion]
    assert [dict(row) for row in store.db.execute("SELECT * FROM workflow_runs ORDER BY created")] == before
    call(store, "consent", enabled=False)
    with pytest.raises(ValueError, match="no longer"):
        call(store, "review", event_id=suggestion["event_id"])
    call(store, "consent", enabled=True)
    assert not call(store, "list")["suggestions"]


def test_latest_run_and_exact_unchanged_revision_required(store):
    ident, definition = workflow(store)
    call(store, "consent", enabled=True)
    first = run(store, ident, definition)
    event_id = call(store, "list")["suggestions"][0]["event_id"]
    newer = store.start_workflow_run(ident)
    assert not call(store, "list")["suggestions"]
    with pytest.raises(ValueError):
        call(store, "review", event_id=event_id)
    store.bind_workflow_run_revision(newer, ident, workflow_revision(definition))
    assert store.finish_workflow_run(newer, "failed")
    second = call(store, "list")["suggestions"][0]
    store.save_workflow("Changed title", definition, ident)
    assert not call(store, "list")["suggestions"]
    with pytest.raises(ValueError):
        call(store, "review", event_id=second["event_id"])
    assert first != newer


def test_review_projects_only_bound_plan_metadata(store):
    definition = {"nodes": [
        {"id": "Private first", "action": "agent", "payload": {"prompt": "Private prompt"}},
        {"id": "Private second", "action": "approval", "depends_on": ["Private first"]},
        {"id": "Private third", "action": "text", "depends_on": ["Private first", "Private second"]},
    ]}
    ident = store.save_workflow("Private title", definition)
    call(store, "consent", enabled=True)
    run_id = run(store, ident, definition)
    suggestion, = call(store, "list")["suggestions"]
    result = call(store, "review", event_id=suggestion["event_id"])
    evidence = result["evidence"]
    assert evidence["run_id"] == run_id and evidence["workflow_id"] == ident
    assert evidence["revision"] == workflow_revision(definition)
    assert 0 < evidence["started"] <= evidence["finished"]
    assert evidence["planned_steps"] == 3 and evidence["dependency_links"] == 3
    assert evidence["actions"] == {"agent": 1, "external_agent": 0, "integration": 0, "approval": 1, "text": 1}
    assert "Private" not in json.dumps(result)
    store.start_workflow_run(ident)
    with pytest.raises(ValueError, match="no longer"):
        call(store, "review", event_id=suggestion["event_id"])


@pytest.mark.parametrize("nodes", [
    [], [{"id": "a", "action": "unknown"}], [{"id": "a"}, {"id": "a"}],
    [{"id": "a", "depends_on": ["missing"]}], [{"id": "a", "depends_on": ["a", "a"]}],
])
def test_invalid_plan_evidence_fails_closed(store, nodes):
    definition = {"nodes": nodes}
    ident = store.save_workflow("Fixture", definition)
    call(store, "consent", enabled=True)
    run(store, ident, definition)
    suggestion, = call(store, "list")["suggestions"]
    with pytest.raises(ValueError, match="structure|dependencies"):
        call(store, "review", event_id=suggestion["event_id"])


def test_missing_or_inverted_run_times_fail_closed(store):
    ident, definition = workflow(store)
    call(store, "consent", enabled=True)
    run_id = run(store, ident, definition)
    suggestion, = call(store, "list")["suggestions"]
    with store.db:
        store.db.execute("UPDATE workflow_runs SET finished=created-1 WHERE id=?", (run_id,))
    with pytest.raises(ValueError, match="evidence"):
        call(store, "review", event_id=suggestion["event_id"])


def test_unbound_cancelled_and_duplicate_workers_never_suggest(store):
    ident, definition = workflow(store)
    call(store, "consent", enabled=True)
    unbound = store.start_workflow_run(ident)
    assert store.finish_workflow_run(unbound, "failed", error="Private")
    assert not call(store, "list")["suggestions"]
    bound = store.start_workflow_run(ident)
    store.bind_workflow_run_revision(bound, ident, workflow_revision(definition))
    with pytest.raises(WorkflowRunAlreadyBound):
        store.bind_workflow_run_revision(bound, ident, workflow_revision(definition))
    assert not store.finish_workflow_run(bound, "failed", only_unbound=True)
    assert store.finish_workflow_run(bound, "cancelled")
    assert not store.finish_workflow_run(bound, "failed")
    assert not call(store, "list")["suggestions"]
    stale = store.start_workflow_run(ident)
    store.save_workflow("Changed", {"nodes": []}, ident)
    with pytest.raises(ValueError, match="changed"):
        store.bind_workflow_run_revision(stale, ident, workflow_revision(definition))


def test_failure_event_and_terminal_state_are_atomic(store):
    ident, definition = workflow(store)
    run_id = store.start_workflow_run(ident)
    store.bind_workflow_run_revision(run_id, ident, workflow_revision(definition))
    with store.db:
        store.db.execute("""CREATE TRIGGER reject_failure_event BEFORE INSERT ON events
            WHEN NEW.kind='workflow_run_failed' BEGIN SELECT RAISE(ABORT,'fixture'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        store.finish_workflow_run(run_id, "failed", error="Private")
    assert store.db.execute("SELECT state FROM workflow_runs WHERE id=?", (run_id,)).fetchone()[0] == "running"
    with store.db:
        store.db.execute("DROP TRIGGER reject_failure_event")
    assert store.finish_workflow_run(run_id, "failed")
    assert not store.finish_workflow_run(run_id, "failed")
    assert store.db.execute("SELECT COUNT(*) FROM events WHERE task_id=? AND kind='workflow_run_failed'", (run_id,)).fetchone()[0] == 1


def test_pagination_and_request_validation(store):
    call(store, "consent", enabled=True)
    for _ in range(23):
        ident, definition = workflow(store)
        run(store, ident, definition)
    first = call(store, "list", before=None)
    assert len(first["suggestions"]) == 20 and first["next_before"] == first["suggestions"][-1]["event_id"]
    second = call(store, "list", before=first["next_before"])
    assert len(second["suggestions"]) == 3 and second["next_before"] is None
    ids = [item["event_id"] for item in first["suggestions"] + second["suggestions"]]
    assert ids == sorted(set(ids), reverse=True)
    for body in ({"action": "workflow_list", "before": True}, {"action": "workflow_consent", "enabled": 1},
                 {"action": "workflow_review", "event_id": 0}, {"action": "workflow_list", "extra": "private"}):
        with pytest.raises(ValueError):
            proactive_request(store, body)
