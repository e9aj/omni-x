import hashlib
import json

from omnix.config import Settings
from omnix.goal_handoff_preview import goal_handoff_preview, goal_step_prompt_parts
from omnix.store import Store
from omnix.task_service import TaskService
from test_goal_transitive_handoff import completed_chain


def test_preview_matches_dispatch_context_without_revealing_text(tmp_path, monkeypatch):
    path = tmp_path / "handoff.sqlite"
    ident, jobs = completed_chain(path)
    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = store.set_goal_state(ident, "paused")
        result = service.goal_execution_preview(ident)["handoff"]
        assert result["status"] == "ready"
        assert [s["milestone"] for s in result["sources"]] == [1, 2, 3, 5, 6, 7]
        assert [s["relation"] for s in result["sources"]][:3] == ["transitive", "direct", "direct"]
        prompt, _, _, context = goal_step_prompt_parts(service, goal, 7)
        assert result["handoff_sha256"] == hashlib.sha256(context.encode()).hexdigest()
        assert result["handoff_chars"] == len(context)
        assert "Synthetic result" not in json.dumps(result) and "Owner reviewed" not in json.dumps(result)
        assert store.db.execute("SELECT count(*) FROM jobs").fetchone()[0] == len(jobs)
        store.set_goal_state(ident, "active")
        queued = service._queue_goal_step(store.get_goal(ident))
        assert store.job(queued)["prompt"] == prompt
    finally:
        service.close()
        store.db.close()


def test_preview_fails_closed_for_changed_prior_evidence(tmp_path):
    path = tmp_path / "handoff.sqlite"
    ident, jobs = completed_chain(path)
    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store)
    try:
        goal = store.set_goal_state(ident, "paused")
        with store.db:
            store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("Changed synthetic result", jobs[0]))
        result = goal_handoff_preview(service, goal)
        assert result["status"] == "unavailable" and result["sources"] == []
        assert result["handoff_sha256"] is None
        assert store.db.execute("SELECT count(*) FROM jobs").fetchone()[0] == len(jobs)
    finally:
        service.close()
        store.db.close()


def test_preview_reports_real_shortening(tmp_path):
    store = Store(tmp_path / "short.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    try:
        goal = store.create_goal("Synthetic review", ["Review first result", "Review second result"])
        store.set_goal_state(goal["id"], "active")
        job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        result = "Synthetic observation " * 30
        assert store.claim_job(job)
        assert store.finish_running_job(job, "completed", result=result)
        store.advance_goal_after_completed_job(job)
        step = store.get_goal(goal["id"])["steps"][0]
        store.accept_goal_step(goal["id"], 0, "Owner observation " * 50, step["criterion_ids"],
                               expected_step_id=step["id"], expected_job_id=job,
                               result_sha256=hashlib.sha256(result.encode()).hexdigest(), result_excerpt=result[:500])
        goal = store.set_goal_state(goal["id"], "paused")
        goal["steps"][1]["prompt"] = "x" * 9000
        review = goal_handoff_preview(service, goal)
        assert review["status"] == "ready"
        assert review["sources"][0]["excerpt_truncated"] or review["sources"][0]["observation_truncated"]
        assert review["handoff_chars"] <= 1000
    finally:
        service.close()
        store.db.close()
