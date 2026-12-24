import hashlib
import json

import pytest

from omnix.config import Settings
from omnix.goal_dependency_impact import goal_dependency_impact
from omnix.goal_evidence_repair import goal_evidence_repair
from omnix.goal_result_check import goal_json_check_criterion
from omnix.store import Store
from omnix.task_service import TaskService


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def impacted(tmp_path):
    store = Store(tmp_path / "impact.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store, workspace=tmp_path)
    goal = store.create_goal("Review local evidence", ["First review", goal_json_check_criterion("/status", '"ready"'), "Final review"])
    step = goal["steps"][1]
    store.configure_goal_json_check(goal["id"], 1, step["id"], step["criterion_ids"][0], "/status", '"ready"')
    store.set_goal_state(goal["id"], "active")
    results = ["Original first evidence", '{"status":"ready"}', "Final result for review"]
    for index, result in enumerate(results):
        job = store.queue_goal_step(goal["id"], index, {"mode": "FREE"})
        assert store.finish_job(job, "completed", result=result)
        current = store.advance_goal_after_completed_job(job)
        step = current["steps"][index]
        if index < 2:
            store.accept_goal_step(goal["id"], index, "Owner verified the saved result.", step["criterion_ids"],
                expected_step_id=step["id"], expected_job_id=job, result_sha256=sha(result), result_excerpt=result,
                _automatic_check=index == 1)
    store.stop_goal(goal["id"], "paused")
    steps = store.get_goal(goal["id"])["steps"]
    changed = "Corrected first evidence"
    with store.db:
        store.db.execute("UPDATE jobs SET result=? WHERE id=?", (changed, steps[0]["job_id"]))
    repair = {"action": "preview", "goal_id": goal["id"], "step_index": 0, "step_id": steps[0]["id"],
              "job_id": steps[0]["job_id"], "result_sha256": sha(changed), "excerpt": changed,
              "evidence": "Owner reviewed the corrected first evidence."}
    preview = goal_evidence_repair(service, repair)
    goal_evidence_repair(service, repair | {"action": "save", "review_sha256": preview["review_sha256"], "confirmed": True})
    try:
        yield store, service, goal["id"], results
    finally:
        service.close(); store.db.close()


def inspect_body(store, goal_id, index):
    step = store.get_goal(goal_id)["steps"][index]
    return {"action": "inspect", "goal_id": goal_id, "step_index": index, "step_id": step["id"], "job_id": step["job_id"]}


def reaffirm(service, body):
    snapshot = goal_dependency_impact(service, body)
    preview_body = body | {"action": "preview", "snapshot_sha256": snapshot["snapshot_sha256"],
                           "note": "Reviewed the corrected source and its effect on this result."}
    preview = goal_dependency_impact(service, preview_body)
    return goal_dependency_impact(service, preview_body | {"action": "save", "review_sha256": preview["review_sha256"], "confirmed": True})


def test_transitive_review_blocks_acceptance_and_preserves_automatic_binding(impacted):
    store, service, goal_id, results = impacted
    before = store.get_goal(goal_id)
    binding = before["steps"][1]["result_binding"]
    assert "automatic_check_sha256" in binding
    assert [b["status"] for b in store.goal_evidence_bindings(goal_id)] == ["current", "upstream_review_required", "upstream_review_required"]
    with pytest.raises(ValueError, match="earlier evidence"):
        goal_dependency_impact(service, inspect_body(store, goal_id, 2))
    final = before["steps"][2]
    with pytest.raises(ValueError, match="upstream"):
        store.accept_goal_step(goal_id, 2, "Owner reviewed final result.", final["criterion_ids"], expected_step_id=final["id"],
            expected_job_id=final["job_id"], result_sha256=sha(results[2]), result_excerpt=results[2])
    reviewed = reaffirm(service, inspect_body(store, goal_id, 1))
    assert reviewed["continued"] is False and reviewed["goal"]["steps"][1]["result_binding"] == binding
    assert reviewed["goal"]["steps"][1]["evidence"] == before["steps"][1]["evidence"]
    assert store.goal_evidence_bindings(goal_id)[2]["status"] == "upstream_review_required"
    reviewed = reaffirm(service, inspect_body(store, goal_id, 2))
    assert reviewed["goal"]["state"] == "paused" and len(store.jobs()) == 3
    assert store.goal_evidence_bindings(goal_id)[2]["status"] == "not_accepted"
    store.accept_goal_step(goal_id, 2, "Owner reviewed final result.", final["criterion_ids"], expected_step_id=final["id"],
        expected_job_id=final["job_id"], result_sha256=sha(results[2]), result_excerpt=results[2])
    assert store.get_goal(goal_id)["state"] == "completed"


def test_stale_snapshot_and_unconfirmed_review_do_not_clear_flags(impacted):
    store, service, goal_id, _ = impacted
    body = inspect_body(store, goal_id, 1)
    snapshot = goal_dependency_impact(service, body)
    preview_body = body | {"action": "preview", "snapshot_sha256": snapshot["snapshot_sha256"],
                           "note": "Reviewed the corrected source and its effect on this result."}
    preview = goal_dependency_impact(service, preview_body)
    save = preview_body | {"action": "save", "review_sha256": preview["review_sha256"], "confirmed": True}
    with pytest.raises(ValueError):
        goal_dependency_impact(service, save | {"confirmed": False})
    with store.db:
        store.db.execute("UPDATE jobs SET result='changed again' WHERE id=?", (body["job_id"],))
    with pytest.raises(ValueError):
        goal_dependency_impact(service, save)
    assert "dependency_impact" in store.get_goal(goal_id)["steps"][1]


def test_late_running_checkpoint_keeps_impact_when_reconciled(impacted):
    store, service, goal_id, _ = impacted
    goal = store.get_goal(goal_id)
    steps = goal["steps"]
    steps[2]["state"] = "running"
    steps[2].pop("dependency_impact")
    changed = "Second correction to first evidence"
    with store.db:
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal_id))
        store.db.execute("UPDATE jobs SET result=? WHERE id=?", (changed, steps[0]["job_id"]))
    body = {"action": "preview", "goal_id": goal_id, "step_index": 0, "step_id": steps[0]["id"],
            "job_id": steps[0]["job_id"], "result_sha256": sha(changed), "excerpt": changed,
            "evidence": "Owner reviewed the second correction to the source."}
    preview = goal_evidence_repair(service, body)
    goal_evidence_repair(service, body | {"action": "save", "review_sha256": preview["review_sha256"], "confirmed": True})
    steps = store.get_goal(goal_id)["steps"]
    assert "dependency_impact" in steps[2]
    steps[2]["state"] = "completed"
    with store.db:
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal_id))
    assert store.goal_evidence_bindings(goal_id)[2]["status"] == "upstream_review_required"


def test_oversized_downstream_tree_cannot_be_reviewed_or_saved(impacted):
    from omnix.goal_recovery_tree import MAX_TASKS

    store, service, goal_id, _ = impacted
    body = inspect_body(store, goal_id, 1)
    for _ in range(MAX_TASKS):
        child = store.create_job("Synthetic settled specialist", parent_job_id=body["job_id"])
        assert store.finish_job(child, "completed", result="Synthetic result")
    before = store.get_goal(goal_id)
    preview = body | {"action": "preview", "snapshot_sha256": "a" * 64,
                      "note": "Owner reviewed the synthetic downstream result."}
    save = preview | {"action": "save", "review_sha256": "b" * 64, "confirmed": True}
    for request in (body, preview, save):
        with pytest.raises(ValueError, match="exceeds the review limit"):
            goal_dependency_impact(service, request)
    assert store.get_goal(goal_id) == before
