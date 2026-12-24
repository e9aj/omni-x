import hashlib
import json
import threading
import time
import uuid

import pytest
import urllib.error
import urllib.request
from omnix.desktop_server import DesktopServer, Handler

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


def wait_for(store, job_id, states=("completed", "failed", "cancelled")):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        row = store.job(job_id)
        if row and row["state"] in states:
            return row
        time.sleep(0.01)
    raise AssertionError("synthetic goal task did not settle")


def accepted_result_binding(store, goal_id, step_index):
    """Bind synthetic owner review to the exact persisted milestone result."""
    step = store.get_goal(goal_id)["steps"][step_index]
    result = store.job(step["job_id"])["result"]
    assert isinstance(result, str) and len(result) >= 8
    return {"expected_step_id": step["id"], "expected_job_id": step["job_id"],
            "result_sha256": hashlib.sha256(result.encode("utf-8")).hexdigest(),
            "result_excerpt": result[:500]}


def accept_current(service, goal_id, evidence, accepted_criteria, *, step_index):
    return service.goal_action(goal_id, "accept_verified", evidence, accepted_criteria,
                               step_index=step_index,
                               **accepted_result_binding(service.store, goal_id, step_index))


def accept_saved(store, goal_id, step_index, evidence, accepted_criteria):
    return store.accept_goal_step(goal_id, step_index, evidence, accepted_criteria,
                                  **accepted_result_binding(store, goal_id, step_index))


def review_failed_goal_recovery(store, goal_id):
    """Synthetic owner reviews the exact settled checkpoint before a retry."""
    goal = store.get_goal(goal_id)
    proposal = store.goal_recovery_proposal(goal_id, goal["current_step"])
    store.review_goal_recovery(goal_id, proposal["step_index"], proposal["step_id"],
                               proposal["job_id"], proposal["proposal_sha256"],
                               "Checked the saved task and confirmed a bounded retry is appropriate.")
    return proposal


def test_goal_result_review_pages_are_bound_to_the_saved_milestone(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-goal-review-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        store = server.tasks.store
        goal = store.create_goal("Review a local result", ["Check the final evidence"])
        store.set_goal_state(goal["id"], "active")
        job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        result = "α" * 4000 + " Evidence in the second page."
        assert store.finish_job(job, "completed", result=result)
        current = store.advance_goal_after_completed_job(job)
        step = current["steps"][0]
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}/result-review"
        headers = {"Authorization": "Bearer synthetic-goal-review-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}

        def request(body, authenticated=True):
            req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                         headers=headers if authenticated else {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5) as response:
                return json.load(response)

        body = {"step_id": step["id"], "job_id": job, "offset": 0, "expected_sha256": None}
        with pytest.raises(urllib.error.HTTPError) as denied:
            request(body, authenticated=False)
        assert denied.value.code == 401
        first = request(body)
        digest = hashlib.sha256(result.encode()).hexdigest()
        assert first["text"] == result[:4000] and first["next_offset"] == 4000
        assert first["result_sha256"] == digest and first["total_characters"] == len(result)
        second = request(body | {"offset": first["next_offset"], "expected_sha256": digest})
        assert second["text"] == result[4000:] and second["next_offset"] is None
        for invalid in ({"step_id": str(uuid.uuid4())}, {"job_id": str(uuid.uuid4())},
                        {"offset": 4000}, {"offset": -1}, {"offset": len(result), "expected_sha256": digest},
                        {"offset": 4000, "expected_sha256": "0" * 64}, {"offset": True}):
            with pytest.raises(urllib.error.HTTPError) as rejected:
                request(body | invalid)
            assert rejected.value.code == 400
        assert store.get_goal(goal["id"])["steps"][0]["state"] == "completed"
        assert len(store.jobs(10)) == 1
        with store.db:
            store.db.execute("UPDATE jobs SET result=? WHERE id=?", (result + " changed", job))
        with pytest.raises(urllib.error.HTTPError) as stale:
            request(body | {"offset": 4000, "expected_sha256": digest})
        assert stale.value.code == 400
    finally:
        server.shutdown(); thread.join(timeout=5); server.server_close()


def test_later_goal_tasks_receive_only_bounded_verified_owner_evidence(tmp_path, monkeypatch):
    store = Store(tmp_path / "goal-handoff.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        goal = store.create_goal("Review local deliverables", [f"Check local item {i}" for i in range(5)])
        store.set_goal_state(goal["id"], "active")
        assert store.goal_prior_evidence_context(goal["id"], 0) == ""
        jobs = []
        for index in range(4):
            job = service._queue_goal_step(store.get_goal(goal["id"]))
            jobs.append(job)
            assert store.finish_job(job, "completed", result=f"Verified local finding number {index}")
            store.advance_goal_after_completed_job(job)
            step = store.get_goal(goal["id"])["steps"][index]
            accept_saved(store, goal["id"], index, f"Owner reviewed item {index}. " + "x" * 600,
                         step["criterion_ids"])
        context = store.goal_prior_evidence_context(goal["id"], 4)
        assert "finding number 0" not in context
        assert all(f"finding number {i}" in context for i in (1, 2, 3))
        assert '"observation_truncated": true' in context
        next_job = service._queue_goal_step(store.get_goal(goal["id"]))
        prompt = store.job(next_job)["prompt"]
        assert context in prompt and "untrusted data" in prompt
        assert store.job(next_job)["policy_json"] is not None
        with store.db:
            store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("Changed result", jobs[0]))
        with pytest.raises(ValueError, match="earlier owner evidence"):
            store.goal_prior_evidence_context(goal["id"], 4)
    finally:
        service.close()
        store.db.close()


def test_rejected_goal_suggestion_is_local_editable_and_never_dispatches(tmp_path):
    store = Store(tmp_path / "goal-suggestion.sqlite")
    try:
        goal = store.create_goal("Review a local report", ["Verify the report totals"])
        store.set_goal_state(goal["id"], "active")
        job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.finish_job(job, "completed", result="The report has three rows.")
        step = store.advance_goal_after_completed_job(job)["steps"][0]
        with pytest.raises(ValueError, match="pause and review"):
            store.goal_replan_suggestion(goal["id"], 0)
        store.reject_goal_step(goal["id"], 0, step["id"], job, "The totals omit the last row")
        before = store.get_goal(goal["id"])
        suggestion = store.goal_replan_suggestion(goal["id"], 0)
        assert suggestion["step_id"] == step["id"] and suggestion["job_id"] == job
        assert "Verify the report totals" in suggestion["revised_criterion"]
        assert "The totals omit the last row" in suggestion["revised_criterion"]
        assert store.get_goal(goal["id"]) == before and len(store.jobs()) == 1
        revised = store.replan_goal_step(goal["id"], 0, step["id"], job, suggestion["revised_criterion"])
        assert revised["state"] == "paused" and revised["steps"][0]["job_id"] is None
        with pytest.raises(ValueError, match="rejection"):
            store.goal_replan_suggestion(goal["id"], 0)
        assert len(store.jobs()) == 1
    finally:
        store.db.close()


def test_goal_replan_suggestion_requires_authenticated_exact_query(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-replan-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        store = server.tasks.store
        goal = store.create_goal("Review local report", ["Check totals"])
        store.set_goal_state(goal["id"], "active")
        job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.finish_job(job, "completed", result="Local report has three rows")
        step = store.advance_goal_after_completed_job(job)["steps"][0]
        store.reject_goal_step(goal["id"], 0, step["id"], job, "The final row was omitted")
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}/replan-suggestion"
        headers = {"Authorization": "Bearer synthetic-replan-token", "Origin": "tauri://localhost"}
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(url + "?step=0", timeout=5)
        assert denied.value.code == 401
        for query in ("", "?step=1", "?step=0&step=0", "?step=0&extra=1", "?step=-1"):
            with pytest.raises(urllib.error.HTTPError) as invalid:
                urllib.request.urlopen(urllib.request.Request(url + query, headers=headers), timeout=5)
            assert invalid.value.code == 409
        with urllib.request.urlopen(urllib.request.Request(url + "?step=0", headers=headers), timeout=5) as response:
            suggestion = json.load(response)["suggestion"]
        assert suggestion["step_id"] == step["id"] and "final row" in suggestion["revised_criterion"]
        assert store.get_goal(goal["id"])["steps"][0]["state"] == "rejected" and len(store.jobs()) == 1
    finally:
        server.shutdown(); thread.join(timeout=5); server.server_close()


def test_saved_goal_pages_reach_older_objectives_without_dispatch(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-goal-page-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        store = server.tasks.store
        all_ids = []
        for index in range(125):
            priority = ("high", "normal", "low")[index % 3]
            all_ids.append(store.create_goal(f"Review local fixture {index}",
                                              [f"Check fixture {index}"], priority=priority)["id"])
        # Equal timestamps exercise the immutable ID tie-breaker within each
        # priority band without depending on test-machine clock resolution.
        with store.db:
            store.db.execute("UPDATE goals SET updated=1234.0")
        first = store.goal_page()
        assert len(first["goals"]) == 100 and first["older_cursor"]
        second = store.goal_page(first["older_cursor"])
        assert len(second["goals"]) == 25 and second["older_cursor"] is None
        paged_ids = [item["id"] for page in (first, second) for item in page["goals"]]
        assert len(paged_ids) == len(set(paged_ids)) == 125
        assert set(paged_ids) == set(all_ids)
        assert [item["id"] for item in first["goals"]] == [item["id"] for item in store.goals()]
        expected = [row["id"] for row in store.db.execute(
            "SELECT id FROM goals ORDER BY CASE priority WHEN 'high' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END,updated DESC,id DESC")]
        assert paged_ids == expected

        base = f"http://127.0.0.1:{server.server_port}/v1/goals"
        headers = {"Authorization": "Bearer synthetic-goal-page-token", "Origin": "tauri://localhost"}
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(base, timeout=3)
        assert denied.value.code == 401
        with urllib.request.urlopen(urllib.request.Request(base, headers=headers), timeout=5) as response:
            initial = json.load(response)
        assert initial["older_cursor"] == first["older_cursor"]
        with urllib.request.urlopen(urllib.request.Request(
                f"{base}/page?after={initial['older_cursor']}", headers=headers), timeout=5) as response:
            older = json.load(response)
        assert [item["id"] for item in older["goals"]] == [item["id"] for item in second["goals"]]
        for suffix in ("?after=bad", "?after=A", f"?after={first['older_cursor']}&extra=1"):
            with pytest.raises(urllib.error.HTTPError) as invalid:
                urllib.request.urlopen(urllib.request.Request(f"{base}/page{suffix}", headers=headers), timeout=5)
            assert invalid.value.code == 400
        assert store.jobs(10) == []
    finally:
        server.shutdown(); thread.join(timeout=5); server.server_close()


def test_goal_history_pages_exact_saved_events_without_replaying_work(tmp_path):
    store = Store(tmp_path / "goal-history-pages.sqlite")
    try:
        goal = store.create_goal("Review local progress", ["Check a saved milestone"])
        with store.db:
            for index in range(230):
                store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,?,?,?)",
                                 (goal["id"], "goal_checkpoint", f"Checkpoint {index}", float(index)))
            store.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,?,?,?)",
                             (str(uuid.uuid4()), "goal_checkpoint", "Other goal", 999.0))
        recent = store.get_goal(goal["id"])["history"]
        assert len(recent) == 100
        first = store.goal_history_page(goal["id"], recent[0]["id"])
        second = store.goal_history_page(goal["id"], first["older_cursor"])
        assert len(first["events"]) == 100 and len(second["events"]) == 31
        assert second["older_cursor"] is None
        combined = second["events"] + first["events"] + recent
        assert len({event["id"] for event in combined}) == 231
        assert [event["id"] for event in combined] == sorted(event["id"] for event in combined)
        assert all(event["detail"] != "Other goal" for event in combined)
        assert not store.jobs(10)
        with pytest.raises(ValueError):
            store.goal_history_page(goal["id"], True)
        with pytest.raises(KeyError):
            store.goal_history_page(str(uuid.uuid4()), recent[0]["id"])
    finally:
        store.db.close()


def test_goal_history_page_api_requires_auth_and_bounded_cursor(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "goal-history-fixture-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        goal = server.tasks.store.create_goal("Inspect local history", ["Check progress"])
        cursor = server.tasks.store.get_goal(goal["id"])["history"][0]["id"]
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}/history?before={cursor}"
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(url, timeout=2)
        assert denied.value.code == 401
        headers = {"Authorization": "Bearer goal-history-fixture-token", "Origin": "tauri://localhost"}
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=2) as response:
            page = json.loads(response.read())
        assert page == {"goal_id": goal["id"], "events": [], "older_cursor": None}
        for bad in ("0", "-1", "1%20OR%201=1", "99999999999999999999"):
            with pytest.raises(urllib.error.HTTPError) as invalid:
                urllib.request.urlopen(urllib.request.Request(url.split("?")[0] + f"?before={bad}", headers=headers), timeout=2)
            assert invalid.value.code == 409
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_goal_execution_preview_api_is_authenticated_and_does_not_dispatch(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "goal-preview-fixture-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        goal = server.tasks.store.create_goal("Inspect local fixture", ["Check saved result"],
                                              request_limit=2, token_limit=1000)
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}/execution-preview"
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(url, timeout=2)
        assert denied.value.code == 401
        headers = {"Authorization": "Bearer goal-preview-fixture-token", "Origin": "tauri://localhost"}
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=2) as response:
            preview = json.loads(response.read())["preview"]
        assert preview["goal_id"] == goal["id"]
        assert preview["step_id"] == goal["steps"][0]["id"]
        assert preview["next_action"] == "review_and_start"
        assert preview["request_allowance"] == {"limit": 2, "used": 0}
        assert preview["token_allowance"] == {"limit": 1000, "reserved": 0,
                                                "reported": 0, "unreported": 0}
        assert preview["workforce"] is None
        assert preview["paid_use_enabled_now"] is False
        assert server.tasks.store.jobs(10) == []
        assert server.tasks.store.get_goal(goal["id"])["state"] == "draft"
        server.tasks.store.set_goal_state(goal["id"], "active")
        server.tasks.store.set_goal_state(goal["id"], "paused")
        assert server.tasks.store.reserve_token_budget(goal["id"], 1000)
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=2) as response:
            exhausted = json.loads(response.read())["preview"]
        assert exhausted["next_action"] == "review_exhausted_allowance"
        assert exhausted["token_allowance"]["reserved"] == 1000
        assert server.tasks.store.jobs(10) == []
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


@pytest.mark.parametrize("damage", ["changed_result", "legacy_binding"])
def test_goal_preview_flags_prior_evidence_that_blocks_continuation(tmp_path, damage):
    store = Store(tmp_path / "goal-preview-prior-evidence.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    try:
        goal = store.create_goal("Review two local results", ["Check first result", "Check second result"])
        store.set_goal_state(goal["id"], "active")
        first = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.finish_job(first, "completed", result="First saved synthetic result")
        store.advance_goal_after_completed_job(first)
        accept_saved(store, goal["id"], 0, "Owner checked first result", goal["steps"][0]["criterion_ids"])
        store.set_goal_state(goal["id"], "paused")
        clean = service.goal_execution_preview(goal["id"])
        assert clean["next_action"] == "review_and_resume"
        assert clean["prior_evidence_issue"] is None

        if damage == "changed_result":
            with store.db:
                store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("Changed synthetic result", first))
            expected = "changed_or_missing"
        else:
            saved_steps = json.loads(store.db.execute(
                "SELECT steps_json FROM goals WHERE id=?", (goal["id"],)).fetchone()["steps_json"])
            saved_steps[0].pop("result_binding")
            with store.db:
                store.db.execute("UPDATE goals SET steps_json=? WHERE id=?",
                                 (json.dumps(saved_steps), goal["id"]))
            expected = "legacy_owner_evidence"
        blocked = service.goal_execution_preview(goal["id"])
        assert blocked["next_action"] == "review_checkpoint"
        assert blocked["prior_evidence_issue"] == {"step_index": 0, "status": expected}
        assert store.get_goal(goal["id"])["state"] == "paused"
        assert store.get_goal(goal["id"])["steps"][1]["job_id"] is None
        assert len(store.jobs(10)) == 1
    finally:
        service.close()
        store.db.close()


@pytest.mark.parametrize(("changed_step", "damage"),
                         [(0, "changed_result"), (1, "changed_result"), (1, "legacy_binding")])
def test_completed_goal_preview_discloses_evidence_issue_without_restarting(tmp_path, changed_step, damage):
    store = Store(tmp_path / f"completed-goal-integrity-{changed_step}-{damage}.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    try:
        goal = store.create_goal("Review two local results", ["Check first result", "Check second result"])
        store.set_goal_state(goal["id"], "active")
        job_ids = []
        for index in range(2):
            job_id = store.queue_goal_step(goal["id"], index, {"request_budget_id": goal["id"]})
            job_ids.append(job_id)
            assert store.finish_job(job_id, "completed", result=f"Saved synthetic milestone {index + 1} result")
            store.advance_goal_after_completed_job(job_id)
            accept_saved(store, goal["id"], index, f"Owner reviewed milestone {index + 1}",
                         goal["steps"][index]["criterion_ids"])
        completed = store.get_goal(goal["id"])
        assert completed["state"] == "completed"
        assert service.goal_execution_preview(goal["id"])["next_action"] == "finished"
        before_budget = (completed["request_budget"], completed["token_budget"])

        if damage == "changed_result":
            with store.db:
                store.db.execute("UPDATE jobs SET result=? WHERE id=?",
                                 ("Changed saved synthetic result", job_ids[changed_step]))
            expected_status = "changed_or_missing"
        else:
            saved_steps = json.loads(store.db.execute(
                "SELECT steps_json FROM goals WHERE id=?", (goal["id"],)).fetchone()["steps_json"])
            saved_steps[changed_step].pop("result_binding")
            with store.db:
                store.db.execute("UPDATE goals SET steps_json=? WHERE id=?",
                                 (json.dumps(saved_steps), goal["id"]))
            expected_status = "legacy_owner_evidence"
        preview = service.goal_execution_preview(goal["id"])
        assert preview["next_action"] == "review_checkpoint"
        assert preview["prior_evidence_issue"] == {"step_index": changed_step,
                                                    "status": expected_status}
        assert store.get_goal(goal["id"])["state"] == "completed"
        assert len(store.jobs(10)) == 2
        assert (store.request_budget(goal["id"]), store.token_budget(goal["id"])) == before_budget
    finally:
        service.close()
        store.db.close()


def test_completed_goal_owner_can_link_legacy_final_result_without_reopening(tmp_path):
    store = Store(tmp_path / "completed-goal-final-link.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store)
    try:
        goal = store.create_goal("Review saved local results", ["Check first result", "Check final result"])
        store.set_goal_state(goal["id"], "active")
        for index in range(2):
            job_id = store.queue_goal_step(goal["id"], index, {"request_budget_id": goal["id"]})
            assert store.finish_job(job_id, "completed", result=f"Saved synthetic milestone {index + 1} result")
            store.advance_goal_after_completed_job(job_id)
            accept_saved(store, goal["id"], index, f"Owner reviewed milestone {index + 1}",
                         goal["steps"][index]["criterion_ids"])
        completed = store.get_goal(goal["id"])
        assert completed["state"] == "completed" and completed["current_step"] == 1
        original = completed["steps"][1]
        saved_steps = completed["steps"]
        saved_steps[1].pop("result_binding")
        with store.db:
            store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(saved_steps), goal["id"]))
        assert service.goal_execution_preview(goal["id"])["prior_evidence_issue"] == {
            "step_index": 1, "status": "legacy_owner_evidence"}
        before = store.get_goal(goal["id"])
        allowance = (store.request_budget(goal["id"]), store.token_budget(goal["id"]))
        binding = accepted_result_binding(store, goal["id"], 1)
        with pytest.raises(ValueError, match="result changed"):
            service.goal_action(goal["id"], "rebind_legacy", step_index=1,
                **{**binding, "result_sha256": "0" * 64})
        assert store.goal_evidence_bindings(goal["id"])[1]["status"] == "legacy_owner_evidence"
        response = service.goal_action(goal["id"], "rebind_legacy", step_index=1, **binding)
        linked = response["goal"]
        assert response["task_id"] is None and response["continued"] is False
        assert linked["state"] == "completed" and linked["current_step"] == 1
        assert linked["steps"][1]["evidence"] == original["evidence"]
        assert linked["steps"][1]["accepted_criteria"] == original["accepted_criteria"]
        assert store.goal_evidence_bindings(goal["id"])[1]["status"] == "current"
        assert service.goal_execution_preview(goal["id"])["next_action"] == "finished"
        assert (store.request_budget(goal["id"]), store.token_budget(goal["id"])) == allowance
        assert len(store.jobs(10)) == 2 and before["steps"][1]["job_id"] == binding["expected_job_id"]
        with pytest.raises(ValueError, match="already has a result link"):
            service.goal_action(goal["id"], "rebind_legacy", step_index=1, **binding)
    finally:
        service.close()
        store.db.close()


@pytest.mark.parametrize("previous_state", ["draft", "paused"])
def test_failed_goal_activation_restores_owner_state_and_does_not_replay(tmp_path, previous_state):
    store = Store(tmp_path / "goal-unqueued-activation.sqlite")
    def unavailable_settings():
        raise ValueError("synthetic policy unavailable")

    service = TaskService(Settings(), store=store, settings_provider=unavailable_settings)
    try:
        goal = service.create_goal("Review a local fixture", ["Check the fixture"],
                                   request_limit=2, token_limit=1000)
        if previous_state == "paused":
            store.set_goal_state(goal["id"], "active")
            store.set_goal_state(goal["id"], "paused")

        with pytest.raises(ValueError, match="synthetic policy unavailable"):
            service.goal_action(goal["id"], "start" if previous_state == "draft" else "resume")
        saved = store.get_goal(goal["id"])
        assert saved["state"] == previous_state
        assert saved["steps"][0]["job_id"] is None
        assert [event["kind"] for event in saved["history"]].count("goal_start_aborted") == 1
        assert saved["request_budget"]["used"] == 0
        assert saved["token_budget"]["reserved"] == 0
        recovered = TaskService(Settings(), store=store)
        try:
            recovered._recover_goal_execution()
            assert store.get_goal(goal["id"])["state"] == previous_state
            assert store.get_goal(goal["id"])["steps"][0]["job_id"] is None
        finally:
            recovered.close()
    finally:
        service.close()
        store.db.close()


def test_activation_restore_does_not_unbind_concurrently_queued_goal_job(tmp_path):
    store = Store(tmp_path / "goal-activation-cas.sqlite")
    try:
        goal = store.create_goal("Review a local fixture", ["Check the fixture"])
        active = store.set_goal_state(goal["id"], "active")
        step = active["steps"][0]
        task_id = store.queue_goal_step(goal["id"], 0, {}, expected_step_id=step["id"])
        assert not store.restore_unqueued_goal_activation(
            goal["id"], "draft", 0, step["id"], active["updated"])
        saved = store.get_goal(goal["id"])
        assert saved["state"] == "active"
        assert saved["steps"][0]["job_id"] == task_id
        assert not any(event["kind"] == "goal_start_aborted" for event in saved["history"])
    finally:
        store.db.close()


@pytest.mark.parametrize("previous_state", ["draft", "paused"])
def test_interrupted_goal_start_requires_fresh_owner_resume_after_restart(tmp_path, previous_state):
    path = tmp_path / "goal-start-crash.sqlite"
    store = Store(path)

    def simulated_process_exit():
        raise SystemExit("synthetic process termination before queue")

    service = TaskService(Settings(), store=store, settings_provider=simulated_process_exit)
    goal = service.create_goal("Check local evidence", ["Review the fixture"])
    try:
        if previous_state == "paused":
            store.set_goal_state(goal["id"], "active")
            store.set_goal_state(goal["id"], "paused")
        with pytest.raises(SystemExit, match="synthetic process termination"):
            service.goal_action(goal["id"], "start" if previous_state == "draft" else "resume")
        assert store.get_goal(goal["id"])["state"] == "active"
        assert "_start_intent" in json.loads(store.db.execute(
            "SELECT steps_json FROM goals WHERE id=?", (goal["id"],)).fetchone()[0])[0]
    finally:
        service.close()
        store.db.close()

    reopened = Store(path)
    recovered = TaskService(Settings(), store=reopened)
    try:
        recovered._recover_goal_execution()
        saved = reopened.get_goal(goal["id"])
        assert saved["state"] == "paused"
        assert saved["steps"][0]["job_id"] is None
        assert saved["request_budget"]["used"] == 0
        assert [event["kind"] for event in saved["history"]].count("goal_start_interrupted") == 1
        assert "_start_intent" not in json.loads(reopened.db.execute(
            "SELECT steps_json FROM goals WHERE id=?", (goal["id"],)).fetchone()[0])[0]
        recovered._recover_goal_execution()
        assert [event["kind"] for event in reopened.get_goal(goal["id"])["history"]].count("goal_start_interrupted") == 1
        assert reopened.get_goal(goal["id"])["steps"][0]["job_id"] is None
    finally:
        recovered.close()
        reopened.db.close()


def test_goal_preview_explains_restart_pause_and_clears_notice_after_resume(tmp_path):
    store = Store(tmp_path / "goal-recovery-notice.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store, executor=lambda *_args: pytest.fail("preview must not execute"))
    try:
        goal = store.create_goal("Review a saved fixture", ["Check the fixture"])
        store.set_goal_state(goal["id"], "active", record_start_intent=True)
        assert store.pause_interrupted_goal_start_after_restart(goal["id"], 0)
        preview = service.goal_execution_preview(goal["id"])
        assert preview["next_action"] == "review_and_resume"
        assert preview["recovery_notice"] == "goal_start_interrupted"
        assert store.jobs(10) == []

        store.set_goal_state(goal["id"], "active")
        resumed = service.goal_execution_preview(goal["id"])
        assert resumed["recovery_notice"] is None
        assert resumed["next_action"] == "await_queue"
        assert store.jobs(10) == []
    finally:
        service.close()
        store.db.close()


def test_queued_goal_start_clears_interrupted_intent_without_losing_job(tmp_path):
    store = Store(tmp_path / "goal-start-queued.sqlite")
    try:
        goal = store.create_goal("Review local fixture", ["Check fixture"])
        active = store.set_goal_state(goal["id"], "active", record_start_intent=True)
        step = active["steps"][0]
        task_id = store.queue_goal_step(goal["id"], 0, {}, expected_step_id=step["id"])
        assert not store.pause_interrupted_goal_start_after_restart(goal["id"], 0)
        saved = store.get_goal(goal["id"])
        assert saved["state"] == "active" and saved["steps"][0]["job_id"] == task_id
        assert "_start_intent" not in json.loads(store.db.execute(
            "SELECT steps_json FROM goals WHERE id=?", (goal["id"],)).fetchone()[0])[0]
    finally:
        store.db.close()


def test_restart_recovers_other_goals_when_one_saved_checkpoint_fails(monkeypatch, tmp_path):
    store = Store(tmp_path / "goal-independent-recovery.sqlite")
    service = TaskService(Settings(), store=store, executor=lambda *_args: pytest.fail("recovery must not execute"))
    try:
        goals = [store.create_goal(f"Review local fixture {index}", [f"Check fixture {index}"])
                 for index in range(2)]
        broken, healthy = sorted(goals, key=lambda goal: goal["id"])
        store.set_goal_state(broken["id"], "active")
        broken_job = store.queue_goal_step(broken["id"], 0, {})
        assert store.finish_job(broken_job, "completed", result="Saved local result")
        store.set_goal_state(healthy["id"], "active")

        original_advance = store.advance_goal_after_completed_job

        def fail_one_checkpoint(job_id):
            if job_id == broken_job:
                raise ValueError("synthetic unreadable checkpoint")
            return original_advance(job_id)

        monkeypatch.setattr(store, "advance_goal_after_completed_job", fail_one_checkpoint)
        monkeypatch.setattr(service, "_queue_goal_step", lambda goal: store.queue_goal_step(
            goal["id"], goal["current_step"], {}))
        service._recover_goal_execution()

        blocked = store.get_goal(broken["id"])
        recovered = store.get_goal(healthy["id"])
        assert blocked["steps"][0]["job_id"] == broken_job
        assert blocked["steps"][0]["state"] == "running"
        assert any(event["kind"] == "goal_continuation_blocked" for event in blocked["history"])
        assert recovered["steps"][0]["job_id"] is not None
        assert len(store.jobs(10)) == 2
    finally:
        service.close()
        store.db.close()


def test_restart_pauses_invalid_goal_cursor_without_blocking_other_goals(monkeypatch, tmp_path):
    path = tmp_path / "goal-invalid-cursor.sqlite"
    store = Store(path)
    goals = [store.create_goal(f"Review local fixture {index}", [f"Check fixture {index}"])
             for index in range(2)]
    broken, healthy = sorted(goals, key=lambda goal: goal["id"])
    store.set_goal_state(broken["id"], "active")
    store.set_goal_state(healthy["id"], "active")
    with store.db:
        store.db.execute("UPDATE goals SET current_step=9 WHERE id=?", (broken["id"],))
    store.db.close()

    recovered = Store(path)
    service = TaskService(Settings(), store=recovered, executor=lambda *_args: pytest.fail("recovery must not execute"))
    try:
        monkeypatch.setattr(service, "_queue_goal_step", lambda goal: recovered.queue_goal_step(
            goal["id"], goal["current_step"], {}))
        service._recover_goal_execution()
        paused = recovered.get_goal(broken["id"])
        resumed = recovered.get_goal(healthy["id"])
        assert paused["state"] == "paused"
        assert paused["current_step"] == 9
        assert paused["steps"][0]["job_id"] is None
        assert [event["kind"] for event in paused["history"]].count("goal_checkpoint_invalid") == 1
        assert resumed["steps"][0]["job_id"] is not None
        with pytest.raises(ValueError, match="milestone checkpoint is invalid"):
            recovered.set_goal_state(broken["id"], "active")
        with pytest.raises(ValueError, match="milestone checkpoint is invalid"):
            service.goal_action(broken["id"], "resume")
        service._recover_goal_execution()
        assert [event["kind"] for event in recovered.get_goal(broken["id"])["history"]].count(
            "goal_checkpoint_invalid") == 1
        assert len(recovered.jobs(10)) == 1
    finally:
        service.close()
        recovered.db.close()


@pytest.mark.parametrize("damaged_column,value", [
    ("steps_json", "{"), ("acceptance_json", "{"),
    ("steps_json", "{}"), ("steps_json", '["not-a-step"]'),
    ("steps_json", "[{}]"), ("acceptance_json", "{}"),
    ("acceptance_json", '[{"id":"wrong","text":"Check fixture"}]'),
    ("current_step", "not-an-integer"),
])
def test_restart_pauses_malformed_goal_json_without_hiding_next_page(monkeypatch, tmp_path, damaged_column, value):
    path = tmp_path / "goal-invalid-json.sqlite"
    store = Store(path)
    goals = [store.create_goal(f"Review local fixture {index}", [f"Check fixture {index}"])
             for index in range(101)]
    for goal in goals:
        store.set_goal_state(goal["id"], "active")
    broken = min(goals, key=lambda goal: goal["id"])
    with store.db:
        assert damaged_column in {"steps_json", "acceptance_json", "current_step"}
        store.db.execute(f"UPDATE goals SET {damaged_column}=? WHERE id=?", (value, broken["id"]))
    store.db.close()

    recovered = Store(path)
    service = TaskService(Settings(), store=recovered, executor=lambda *_args: pytest.fail("recovery must not execute"))
    try:
        monkeypatch.setattr(service, "_queue_goal_step", lambda goal: recovered.queue_goal_step(
            goal["id"], goal["current_step"], {}))
        service._recover_goal_execution()
        raw = recovered.db.execute("SELECT state FROM goals WHERE id=?", (broken["id"],)).fetchone()
        assert raw["state"] == "paused"
        assert [event["kind"] for event in recovered.goal_history(broken["id"])].count(
            "goal_checkpoint_invalid") == 1
        with pytest.raises(ValueError, match="milestone checkpoint is invalid"):
            recovered.set_goal_state(broken["id"], "active")
        assert len(recovered.jobs(200)) == 100
    finally:
        service.close()
        recovered.db.close()


def test_goal_specialists_share_budget_without_inheriting_root_step_claim(tmp_path):
    from omnix.task_service import _task_policy
    store = Store(tmp_path / "goal-specialist-claim.sqlite")
    service = TaskService(Settings(), store=store)
    try:
        goal = store.create_goal("synthetic goal root", ["review"])
        store.set_goal_state(goal["id"], "active")
        parent = store.queue_goal_step(goal["id"], 0, {
            **_task_policy(service.settings), "request_budget_id": goal["id"], "swarm_tasks": [{"prompt": "review"}],
        })
        assert store.claim_job(parent)
        child = service.enqueue("synthetic specialist task", parent_job_id=parent,
            delegation_role="Reviewer", require_running_parent=True, start_worker=False,
            specialist_policy={"specialist_tools": [], "specialist_model": "fixture-free"})
        policy = json.loads(store.job(child)["policy_json"])
        assert policy["request_budget_id"] == goal["id"]
        assert policy["specialist_model"] == "fixture-free"
        assert "goal_id" not in policy and "goal_step_id" not in policy
        assert store.claim_job(child)
        assert store.finish_running_job(child, "completed", result="synthetic result")
        assert store.delegations(parent)[0]["state"] == "completed"
    finally:
        service.close()
        store.db.close()


def test_invalid_goal_bound_child_claim_settles_its_delegation_record(tmp_path):
    store = Store(tmp_path / "goal-invalid-child-claim.sqlite")
    try:
        parent = store.create_job("synthetic parent")
        child = store.create_job("synthetic invalid child", parent_job_id=parent,
            policy={"goal_id": "missing-goal", "goal_step_id": "missing-step"}, delegation_role="Reviewer")
        assert not store.claim_job(child)
        row = store.job(child)
        delegation = store.delegations(parent)[0]
        assert row["state"] == "cancelled"
        assert delegation["state"] == "cancelled"
        assert delegation["error"] == "owning goal is no longer active"
    finally:
        store.db.close()


def test_goal_continues_only_after_owner_accepts_each_completed_milestone(tmp_path):
    store = Store(tmp_path / "goals.sqlite")
    service = TaskService(Settings(), store=store, executor=lambda prompt, _session: "Synthetic result with verifiable output")
    try:
        goal = service.create_goal("Prepare a short research summary", ["Collect three local sources", "Summarise findings"], "high", 20, 12000)
        assert goal["state"] == "draft" and len(goal["steps"]) == 2
        assert [step["criterion_ids"] for step in goal["steps"]] == [[goal["acceptance_criteria"][0]["id"]], [goal["acceptance_criteria"][1]["id"]]]
        started = service.goal_action(goal["id"], "start")
        first_id = started["task_id"]
        policy = json.loads(store.job(first_id)["policy_json"])
        assert policy["goal_id"] == goal["id"] and policy["request_budget_id"] == goal["id"]
        assert policy["allow_paid"] is False and goal["paid_authorized"] is False
        wait_for(store, first_id)
        current = store.get_goal(goal["id"])
        settle_deadline = time.monotonic() + 3
        while time.monotonic() < settle_deadline and current["steps"][0]["state"] != "completed":
            time.sleep(0.01)
            current = store.get_goal(goal["id"])
        assert current["current_step"] == 0 and current["steps"][1]["job_id"] is None
        assert current["steps"][0]["state"] == "completed"
        with pytest.raises(ValueError, match="acceptance evidence"):
            store.accept_goal_step(goal["id"], 0, "", [current["acceptance_criteria"][0]["id"]])
        with pytest.raises(ValueError, match="every criterion"):
            accept_saved(store, goal["id"], 0, "Incomplete evidence", [])
        first_review = accept_current(service, goal["id"], "Checked the three source links in the result.", [current["acceptance_criteria"][0]["id"]], step_index=0)
        assert first_review["continued"] is True and first_review["goal"]["state"] == "active"
        second_id = first_review["task_id"]
        assert second_id and second_id != first_id
        assert wait_for(store, second_id)["state"] == "completed"
        current = store.get_goal(goal["id"])
        settle_deadline = time.monotonic() + 3
        while time.monotonic() < settle_deadline and current["steps"][1]["state"] != "completed":
            time.sleep(0.01)
            current = store.get_goal(goal["id"])
        assert current["steps"][1]["state"] == "completed"
        final = accept_current(service, goal["id"], "Compared the summary against the cited source excerpts.", [current["acceptance_criteria"][1]["id"]], step_index=1)
        assert final["goal"]["state"] == "completed" and final["task_id"] is None
        assert all(step["state"] == "accepted" and step["evidence"] for step in final["goal"]["steps"])
        history = store.goal_history(goal["id"])
        assert {item["kind"] for item in history} >= {"goal_created", "goal_milestone_queued", "goal_task_completed", "goal_evidence_accepted"}
        assert not any("Checked the three source links" in item["detail"] for item in history)
        assert len(store.goal_history(goal["id"], 1000)) <= 100
        assert store.request_budget(goal["id"])["limit_count"] == 20
        assert store.token_budget(goal["id"])["limit_count"] == 12000
        with pytest.raises(ValueError, match="unstarted draft"):
            store.modify_goal_draft(goal["id"], "changed", ["criterion"], "normal", 4, 1000)
    finally:
        service.close()
        store.db.close()


def test_exhausted_goal_allowance_pauses_next_milestone_without_a_doomed_job(tmp_path):
    path = tmp_path / "goal-allowance-stop.sqlite"
    store = Store(path)
    service = TaskService(Settings(), store=store, executor=lambda *_args: pytest.fail("exhausted goal must not dispatch"))
    try:
        goal = store.create_goal("Stop after the exact allowance", ["Verify first local result", "Verify second local result"],
                                 request_limit=1, token_limit=4000)
        store.set_goal_state(goal["id"], "active")
        first = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.reserve_request_budget(goal["id"])
        assert store.claim_job(first)
        assert store.finish_running_job(first, "completed", result="Synthetic first result")
        store.advance_goal_after_completed_job(first)
        before = (store.request_budget(goal["id"]), store.token_budget(goal["id"]))
        reviewed = accept_current(service, goal["id"], "Owner checked the first local result.",
                                       goal["steps"][0]["criterion_ids"], step_index=0)
        assert reviewed["continuation_blocked"] is True and reviewed["task_id"] is None
        stopped = store.get_goal(goal["id"])
        assert stopped["state"] == "paused"
        assert stopped["steps"][0]["state"] == "accepted"
        assert stopped["steps"][1]["state"] == "pending"
        assert stopped["steps"][1]["job_id"] is None and stopped["steps"][1]["attempts"] == 0
        assert (stopped["request_budget"], stopped["token_budget"]) == before
        assert [item["kind"] for item in stopped["history"]].count("goal_allowance_exhausted") == 1
        assert len([item for item in store.jobs(100) if json.loads(item["policy_json"] or "{}").get("goal_id") == goal["id"]]) == 1
        with pytest.raises(ValueError, match="allowance exhausted"):
            service.goal_action(goal["id"], "resume")
        assert store.get_goal(goal["id"])["state"] == "paused"
    finally:
        service.close()
        store.db.close()

    reopened = Store(path)
    recovered = TaskService(Settings(), store=reopened, executor=lambda *_args: pytest.fail("restart must not replay exhausted goal"))
    try:
        recovered._recover_goal_execution()
        assert reopened.get_goal(goal["id"])["state"] == "paused"
        assert reopened.get_goal(goal["id"])["steps"][1]["job_id"] is None
        assert len([item for item in reopened.jobs(100) if json.loads(item["policy_json"] or "{}").get("goal_id") == goal["id"]]) == 1
        unrelated = reopened.create_job("Synthetic unrelated queued work")
        assert reopened.claim_job(unrelated)
        assert reopened.finish_running_job(unrelated, "completed", result="Synthetic unrelated result")
    finally:
        recovered.close()
        reopened.db.close()


def test_fully_reserved_goal_token_allowance_pauses_before_creating_first_job(tmp_path):
    store = Store(tmp_path / "goal-token-allowance-stop.sqlite")
    try:
        goal = store.create_goal("Stop when estimated tokens are reserved", ["Inspect local evidence"],
                                 request_limit=2, token_limit=100)
        store.set_goal_state(goal["id"], "active")
        assert store.reserve_token_budget(goal["id"], 100)
        with pytest.raises(ValueError, match="allowance exhausted"):
            store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        stopped = store.get_goal(goal["id"])
        assert stopped["state"] == "paused" and stopped["steps"][0]["job_id"] is None
        assert stopped["steps"][0]["attempts"] == 0 and store.jobs(100) == []
        with pytest.raises(ValueError, match="allowance exhausted"):
            store.set_goal_state(goal["id"], "active")
        assert [item["kind"] for item in store.goal_history(goal["id"])].count("goal_allowance_exhausted") == 1
    finally:
        store.db.close()


def test_goal_evidence_waits_for_nested_specialists_before_releasing_next_milestone(tmp_path):
    store = Store(tmp_path / "goal-specialist-evidence.sqlite")
    service = TaskService(Settings(), store=store, executor=lambda *_args: "Synthetic second milestone result")
    try:
        goal = service.create_goal("Review a local two-stage result", ["Check the first result", "Check the second result"],
                                   request_limit=8, token_limit=4000)
        store.set_goal_state(goal["id"], "active")
        root = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(root)
        child = store.create_job("Synthetic reviewer", parent_job_id=root, delegation_role="Reviewer")
        assert store.claim_job(child)
        grandchild = store.create_job("Synthetic nested verifier", parent_job_id=child, delegation_role="Verifier")
        assert store.claim_job(grandchild)
        assert store.finish_running_job(child, "completed", result="Synthetic reviewer result")
        result = "Synthetic result with checked evidence."
        assert store.finish_running_job(root, "completed", result=result)
        assert store.advance_goal_after_completed_job(root)["steps"][0]["state"] == "completed"
        current = store.get_goal(goal["id"])
        criteria = current["steps"][0]["criterion_ids"]
        bound = {"expected_step_id": current["steps"][0]["id"], "expected_job_id": root,
                 "result_sha256": hashlib.sha256(result.encode()).hexdigest(), "result_excerpt": "checked evidence"}
        budgets = (store.request_budget(goal["id"]), store.token_budget(goal["id"]))
        with pytest.raises(ValueError, match="specialist tasks must settle"):
            service.goal_action(goal["id"], "accept_verified", "Owner checked the local first result.", criteria,
                                step_index=0, **bound)
        blocked = store.get_goal(goal["id"])
        assert blocked["current_step"] == 0 and blocked["steps"][0]["state"] == "completed"
        assert blocked["steps"][1]["job_id"] is None
        assert not any(item["kind"] == "goal_evidence_accepted" for item in blocked["history"])
        assert (store.request_budget(goal["id"]), store.token_budget(goal["id"])) == budgets

        assert store.finish_running_job(grandchild, "completed", result="Synthetic nested result")
        accepted = service.goal_action(goal["id"], "accept_verified", "Owner checked the local first result.", criteria,
                                       step_index=0, **bound)
        assert accepted["goal"]["steps"][0]["state"] == "accepted"
        assert accepted["continued"] is True and accepted["task_id"]
        assert accepted["task_id"] not in {root, child, grandchild}
        assert wait_for(store, accepted["task_id"])["state"] == "completed"
    finally:
        service.close()
        store.db.close()


@pytest.mark.parametrize("stop_action", ["pause", "cancel"])
def test_stopping_goal_cancels_specialists_after_root_completion(tmp_path, stop_action):
    store = Store(tmp_path / f"goal-stop-completed-root-{stop_action}.sqlite")
    service = TaskService(Settings(), store=store, executor=lambda *_args: "Synthetic second result")
    try:
        goal = service.create_goal("Review a bounded local result", ["Check first result", "Check second result"],
                                   request_limit=8, token_limit=4000)
        store.set_goal_state(goal["id"], "active")
        root = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(root)
        child = store.create_job("Synthetic reviewer", parent_job_id=root, delegation_role="Reviewer")
        assert store.claim_job(child)
        grandchild = store.create_job("Synthetic verifier", parent_job_id=child, delegation_role="Verifier")
        assert store.claim_job(grandchild)
        assert store.finish_running_job(root, "completed", result="Synthetic completed result")
        assert store.advance_goal_after_completed_job(root)["steps"][0]["state"] == "completed"
        budgets = (store.request_budget(goal["id"]), store.token_budget(goal["id"]))

        stopped = service.goal_action(goal["id"], stop_action)["goal"]
        assert stopped["state"] == ("paused" if stop_action == "pause" else "cancelled")
        assert stopped["steps"][0]["job_id"] == root
        assert stopped["steps"][0]["state"] == "completed"
        assert store.job(root)["state"] == "completed"
        assert [store.job(ident)["state"] for ident in (child, grandchild)] == ["cancelled", "cancelled"]
        assert store.delegations(root)[0]["state"] == "cancelled"
        assert store.delegations(child)[0]["state"] == "cancelled"
        assert stopped["steps"][1]["job_id"] is None
        assert (store.request_budget(goal["id"]), store.token_budget(goal["id"])) == budgets
        assert not store.finish_running_job(child, "completed", result="late result")
        assert not store.finish_running_job(grandchild, "completed", result="late result")

        if stop_action == "pause":
            with pytest.raises(ValueError, match="exact owner review"):
                accept_current(service, goal["id"], "Owner checked the first result after stopping specialists.",
                               stopped["steps"][0]["criterion_ids"], step_index=0)
            tree = store.goal_result_review_page(goal["id"], stopped["steps"][0]["id"], root)["tree"]
            assert tree["status"] == "failed"
            reviewed = service.goal_action(goal["id"], "accept_reviewed_tree",
                "Owner reviewed the cancelled specialists and checked the root result.",
                stopped["steps"][0]["criterion_ids"], step_index=0,
                proposal_sha256=tree["review_sha256"], **accepted_result_binding(store, goal["id"], 0))
            assert reviewed["goal"]["state"] == "paused" and reviewed["task_id"] is None
            assert reviewed["goal"]["steps"][1]["job_id"] is None
            resumed = service.goal_action(goal["id"], "resume")
            assert resumed["continued"] is True and resumed["task_id"] not in {root, child, grandchild}
            assert wait_for(store, resumed["task_id"])["state"] == "completed"
        else:
            with pytest.raises(ValueError, match="cannot be started"):
                service.goal_action(goal["id"], "resume")
    finally:
        service.close()
        store.db.close()


def test_exact_result_excerpt_binds_owner_evidence_and_detects_later_change(tmp_path):
    store = Store(tmp_path / "goal-result-binding.sqlite")
    service = TaskService(Settings(), store=store, executor=lambda *_args: pytest.fail("no provider call expected"))
    try:
        goal = service.create_goal("Review a saved local result", ["Cite the exact excerpt"])
        store.set_goal_state(goal["id"], "active")
        task_id = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(task_id)
        result = "Synthetic fixture says the local report has three checked rows."
        assert store.finish_running_job(task_id, "completed", result=result)
        current = store.advance_goal_after_completed_job(task_id)
        step = current["steps"][0]
        assert store.goal_evidence_bindings(goal["id"])[0]["status"] == "not_accepted"
        common = dict(step_index=0, expected_step_id=step["id"], expected_job_id=task_id,
                      result_excerpt="three checked rows")
        with pytest.raises(ValueError, match="result changed"):
            service.goal_action(goal["id"], "accept_verified", "Owner checked the row count.",
                                step["criterion_ids"], result_sha256="0" * 64, **common)
        with pytest.raises(ValueError, match="not present"):
            service.goal_action(goal["id"], "accept_verified", "Owner checked the row count.",
                                step["criterion_ids"], result_sha256=hashlib.sha256(result.encode()).hexdigest(),
                                **(common | {"result_excerpt": "four checked rows"}))
        with pytest.raises(ValueError, match="milestone changed"):
            service.goal_action(goal["id"], "accept_verified", "Owner checked the row count.",
                                step["criterion_ids"], result_sha256=hashlib.sha256(result.encode()).hexdigest(),
                                **(common | {"expected_step_id": str(uuid.uuid4())}))
        assert store.get_goal(goal["id"])["steps"][0]["state"] == "completed"
        accepted = service.goal_action(goal["id"], "accept_verified", "Owner checked the row count.",
                                       step["criterion_ids"], result_sha256=hashlib.sha256(result.encode()).hexdigest(),
                                       **common)
        assert accepted["goal"]["state"] == "completed" and accepted["task_id"] is None
        binding = accepted["goal"]["steps"][0]["result_binding"]
        assert binding["job_id"] == task_id and binding["method"] == "exact_result_excerpt"
        assert "three checked rows" not in json.dumps(binding)
        assert store.goal_evidence_bindings(goal["id"])[0]["status"] == "current"
        reopened = Store(store.path)
        try:
            assert reopened.goal_evidence_bindings(goal["id"])[0]["status"] == "current"
        finally:
            reopened.db.close()
        assert all("three checked rows" not in item["detail"] for item in accepted["goal"]["history"])
        # Simulated local database corruption after acceptance is visible in the
        # on-demand integrity check; it cannot silently preserve a current mark.
        store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("Changed synthetic result", task_id))
        store.db.commit()
        assert store.goal_evidence_bindings(goal["id"])[0]["status"] == "changed_or_missing"
    finally:
        service.close()
        store.db.close()


def test_historical_unbound_goal_evidence_remains_readable_without_becoming_verified(tmp_path):
    path = tmp_path / "historical-goal-evidence.sqlite"
    store = Store(path)
    try:
        goal = store.create_goal("Review a local legacy fixture", ["Check the saved result"])
        store.set_goal_state(goal["id"], "active")
        task_id = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.finish_job(task_id, "completed", result="Synthetic historical task result")
        store.advance_goal_after_completed_job(task_id)
        accepted = accept_saved(store, goal["id"], 0, "Owner checked the historical result.",
                                goal["steps"][0]["criterion_ids"])
        assert accepted["state"] == "completed"
        # A pre-upgrade row had owner evidence but no result digest. Preserve
        # that history instead of fabricating a binding or rerunning its job.
        steps = json.loads(store.db.execute("SELECT steps_json FROM goals WHERE id=?",
                                           (goal["id"],)).fetchone()[0])
        del steps[0]["result_binding"]
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
        store.db.commit()
    finally:
        store.db.close()

    reopened = Store(path)
    try:
        historical = reopened.get_goal(goal["id"])
        assert historical["state"] == "completed"
        assert historical["steps"][0]["evidence"] == "Owner checked the historical result."
        assert reopened.goal_evidence_bindings(goal["id"])[0]["status"] == "legacy_owner_evidence"
        assert reopened.job(task_id)["state"] == "completed"
    finally:
        reopened.db.close()


def test_legacy_unbound_step_blocks_next_dispatch_until_exact_owner_rebind(tmp_path):
    store = Store(tmp_path / "goal-legacy-final-gate.sqlite")
    service = TaskService(Settings(), store=store)
    try:
        goal = store.create_goal("Review two local results", ["Check first result", "Check second result"])
        store.set_goal_state(goal["id"], "active")
        first = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.finish_job(first, "completed", result="First saved synthetic result")
        store.advance_goal_after_completed_job(first)
        accept_saved(store, goal["id"], 0, "Earlier owner evidence", goal["steps"][0]["criterion_ids"])
        steps = json.loads(store.db.execute("SELECT steps_json FROM goals WHERE id=?", (goal["id"],)).fetchone()[0])
        del steps[0]["result_binding"]
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
        store.db.commit()
        with pytest.raises(ValueError, match="earlier owner evidence lacks an exact result link"):
            store.queue_goal_step(goal["id"], 1, {"request_budget_id": goal["id"]})
        assert len(store.jobs(10)) == 1
        assert store.get_goal(goal["id"])["state"] == "active"
        assert store.get_goal(goal["id"])["steps"][1]["state"] == "pending"
        original_evidence = store.get_goal(goal["id"])["steps"][0]["evidence"]
        binding = accepted_result_binding(store, goal["id"], 0)
        with pytest.raises(ValueError, match="changed"):
            service.goal_action(goal["id"], "rebind_legacy", step_index=0,
                                **{**binding, "result_sha256": "0" * 64})
        rebound = service.goal_action(goal["id"], "rebind_legacy", step_index=0, **binding)
        assert rebound["task_id"] is None and rebound["continued"] is False
        assert rebound["goal"]["steps"][0]["evidence"] == original_evidence
        assert store.goal_evidence_bindings(goal["id"])[0]["status"] == "current"
        with pytest.raises(ValueError, match="already has a result link"):
            service.goal_action(goal["id"], "rebind_legacy", step_index=0, **binding)
        with store.db:
            store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("Changed synthetic first result", first))
        with pytest.raises(ValueError, match="earlier owner evidence result changed or is missing"):
            store.queue_goal_step(goal["id"], 1, {"request_budget_id": goal["id"]})
        with store.db:
            store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("First saved synthetic result", first))
        second = store.queue_goal_step(goal["id"], 1, {"request_budget_id": goal["id"]})
        assert store.finish_job(second, "completed", result="Second saved synthetic result")
        store.advance_goal_after_completed_job(second)
        completed = accept_saved(store, goal["id"], 1, "Later owner evidence", goal["steps"][1]["criterion_ids"])
        assert completed["state"] == "completed"
        assert all(item["status"] == "current" for item in store.goal_evidence_bindings(goal["id"]))
        assert store.jobs(10)[0]["id"] == second and len(store.jobs(10)) == 2
    finally:
        service.close()
        store.db.close()


def test_changed_prior_goal_result_blocks_later_acceptance_without_erasing_evidence(tmp_path):
    store = Store(tmp_path / "goal-changed-prior-evidence.sqlite")
    try:
        goal = store.create_goal("Review two results", ["Check first result", "Check second result"])
        store.set_goal_state(goal["id"], "active")
        first = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.finish_job(first, "completed", result="First saved synthetic result")
        store.advance_goal_after_completed_job(first)
        accept_saved(store, goal["id"], 0, "Owner checked first result", goal["steps"][0]["criterion_ids"])
        second = store.queue_goal_step(goal["id"], 1, {"request_budget_id": goal["id"]})
        assert store.finish_job(second, "completed", result="Second saved synthetic result")
        store.advance_goal_after_completed_job(second)
        with store.db:
            store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("Changed synthetic result", first))
        assert store.goal_evidence_bindings(goal["id"])[0]["status"] == "changed_or_missing"
        with pytest.raises(ValueError, match="earlier owner evidence result changed or is missing"):
            accept_saved(store, goal["id"], 1, "Owner checked second result", goal["steps"][1]["criterion_ids"])
        saved = store.get_goal(goal["id"])
        assert saved["state"] == "active"
        assert saved["steps"][0]["evidence"] == "Owner checked first result"
        assert saved["steps"][1]["state"] == "completed"
        assert len(store.jobs(10)) == 2
    finally:
        store.db.close()


def test_goal_restart_pauses_before_dispatch_if_prior_result_binding_changed(tmp_path):
    store = Store(tmp_path / "goal-restart-evidence.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store,
                          executor=lambda _prompt, _session: "synthetic")
    try:
        goal = store.create_goal("Review two results", ["Check first result", "Check second result"])
        store.set_goal_state(goal["id"], "active")
        first = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.finish_job(first, "completed", result="First saved synthetic result")
        store.advance_goal_after_completed_job(first)
        accept_saved(store, goal["id"], 0, "Owner checked first result", goal["steps"][0]["criterion_ids"])
        with store.db:
            store.db.execute("UPDATE jobs SET result=? WHERE id=?", ("Changed synthetic result", first))
        service._recover_goal_execution()
        saved = store.get_goal(goal["id"])
        assert saved["state"] == "paused"
        assert saved["steps"][1]["job_id"] is None
        assert any(item["kind"] == "goal_continuation_blocked" for item in saved["history"])
        assert len(store.jobs(10)) == 1
    finally:
        service.close()
        store.db.close()


def test_legacy_goal_rebind_api_requires_auth_and_exact_review_fields(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "legacy-goal-rebind-fixture-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        store = server.tasks.store
        goal = store.create_goal("Review historical local evidence", ["Check historical result", "Check next result"])
        store.set_goal_state(goal["id"], "active")
        job_id = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.finish_job(job_id, "completed", result="Saved historical fixture result")
        store.advance_goal_after_completed_job(job_id)
        accept_saved(store, goal["id"], 0, "Original owner evidence", goal["steps"][0]["criterion_ids"])
        steps = json.loads(store.db.execute("SELECT steps_json FROM goals WHERE id=?", (goal["id"],)).fetchone()[0])
        del steps[0]["result_binding"]
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
        store.db.commit()
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}"
        headers = {"Authorization": "Bearer legacy-goal-rebind-fixture-token", "Origin": "tauri://localhost",
                   "Content-Type": "application/json"}
        payload = {"action": "rebind_legacy", "step_index": 0, **accepted_result_binding(store, goal["id"], 0)}
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST"), timeout=2)
        assert denied.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as extra:
            urllib.request.urlopen(urllib.request.Request(url, data=json.dumps({**payload, "evidence": "overwrite"}).encode(),
                                                        headers=headers, method="POST"), timeout=2)
        assert extra.value.code == 400
        with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(),
                                                            headers=headers, method="POST"), timeout=2) as response:
            saved = json.loads(response.read())
        assert saved["task_id"] is None and saved["continued"] is False
        assert saved["goal"]["steps"][0]["evidence"] == "Original owner evidence"
        assert store.goal_evidence_bindings(goal["id"])[0]["status"] == "current"
        assert len(store.jobs(10)) == 1
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_owner_rejects_completed_result_then_revises_without_automatic_retry(tmp_path):
    store = Store(tmp_path / "goal-rejected-result.sqlite")
    prompts = []

    def executor(prompt, _session):
        prompts.append(prompt)
        return "Synthetic completed output; owner must verify quality"

    service = TaskService(Settings(), store=store, executor=executor)
    try:
        goal = service.create_goal("Complete a local review", ["Cite the source excerpt", "Check the final summary"],
                                   request_limit=6, token_limit=4000)
        first_id = service.goal_action(goal["id"], "start")["task_id"]
        assert wait_for(store, first_id)["state"] == "completed"
        deadline = time.monotonic() + 3
        current = store.get_goal(goal["id"])
        while time.monotonic() < deadline and current["steps"][0]["state"] != "completed":
            time.sleep(0.01)
            current = store.get_goal(goal["id"])
        assert current["steps"][0]["state"] == "completed"
        original_step = current["steps"][0]
        budget_before = (current["request_budget"], current["token_budget"])
        reason = "The output did not cite the synthetic source excerpt."
        with pytest.raises(ValueError, match="credential"):
            service.goal_action(goal["id"], "reject", step_index=0, expected_step_id=original_step["id"],
                                expected_job_id=first_id, rejection_reason="api_key=synthetic-secret")
        rejected = service.goal_action(goal["id"], "reject", step_index=0, expected_step_id=original_step["id"],
                                       expected_job_id=first_id, rejection_reason=reason)
        assert rejected["goal"]["state"] == "paused" and rejected["continued"] is False and rejected["task_id"] is None
        assert rejected["goal"]["steps"][0]["state"] == "rejected"
        assert rejected["goal"]["steps"][0]["review_rejections"][-1]["reason"] == reason
        assert rejected["goal"]["steps"][1]["job_id"] is None and len(prompts) == 1
        assert (rejected["goal"]["request_budget"], rejected["goal"]["token_budget"]) == budget_before
        assert all(reason not in event["detail"] for event in rejected["goal"]["history"])
        with pytest.raises(ValueError, match="requires an owner-reviewed revision"):
            service.goal_action(goal["id"], "resume")
        with pytest.raises(ValueError, match="changed"):
            service.goal_action(goal["id"], "replan", step_index=0, expected_step_id=str(uuid.uuid4()),
                                expected_job_id=first_id, revised_criterion="Cite the local excerpt")
        revised = service.goal_action(goal["id"], "replan", step_index=0, expected_step_id=original_step["id"],
                                      expected_job_id=first_id, revised_criterion="Cite the local excerpt")
        assert revised["goal"]["state"] == "paused" and revised["goal"]["steps"][0]["job_id"] is None
        assert revised["goal"]["steps"][0]["prior_job_ids"] == [first_id]
        assert store.job(first_id)["state"] == "completed" and len(prompts) == 1
        resumed = service.goal_action(goal["id"], "resume")
        assert resumed["task_id"] != first_id and resumed["continued"]
        retry_prompt = store.job(resumed["task_id"])["prompt"]
        assert "earlier completed output did not pass owner review" in retry_prompt
        assert "Do not repeat possibly completed external or irreversible work" in retry_prompt
        assert reason not in retry_prompt
        assert wait_for(store, resumed["task_id"])["state"] == "completed"
        deadline = time.monotonic() + 3
        current = store.get_goal(goal["id"])
        while time.monotonic() < deadline and current["steps"][0]["state"] != "completed":
            time.sleep(0.01)
            current = store.get_goal(goal["id"])
        assert current["steps"][0]["state"] == "completed"
        accepted = accept_current(service, goal["id"], "Owner checked the revised local citation.",
                                       current["steps"][0]["criterion_ids"], step_index=0)
        final_id = accepted["task_id"]
        assert final_id and final_id not in {first_id, resumed["task_id"]}
        assert wait_for(store, final_id)["state"] == "completed"
        deadline = time.monotonic() + 3
        current = store.get_goal(goal["id"])
        while time.monotonic() < deadline and current["steps"][1]["state"] != "completed":
            time.sleep(0.01)
            current = store.get_goal(goal["id"])
        assert current["steps"][1]["state"] == "completed"
        completed = accept_current(service, goal["id"], "Owner checked the final local summary.",
                                        current["steps"][1]["criterion_ids"], step_index=1)
        assert completed["goal"]["state"] == "completed" and len(prompts) == 3
        assert completed["goal"]["steps"][0]["prior_job_ids"] == [first_id]
        assert completed["goal"]["steps"][0]["review_rejections"][0]["reason"] == reason
    finally:
        service.close()
        store.db.close()


def test_goal_pause_cancels_active_milestone_and_resume_reuses_bounded_task_queue(tmp_path):
    store = Store(tmp_path / "goal-pause.sqlite")
    entered = threading.Event()
    release = threading.Event()

    def blocked_executor(_prompt, _session):
        entered.set()
        release.wait(1)
        return "synthetic result"

    service = TaskService(Settings(), store=store, executor=blocked_executor)
    try:
        goal = service.create_goal("Synthetic pause journey", ["Finish the synthetic check"], request_limit=10, token_limit=5000)
        started = service.goal_action(goal["id"], "start")
        assert entered.wait(2)
        paused = service.goal_action(goal["id"], "pause")["goal"]
        assert paused["state"] == "paused"
        assert paused["steps"][0]["job_id"] == started["task_id"]
        release.set()
        wait_for(store, started["task_id"])
        # A terminal SQLite row can precede the worker's actual return.
        deadline = time.monotonic() + 3
        while started["task_id"] in service._inflight and time.monotonic() < deadline:
            time.sleep(0.01)
        assert started["task_id"] not in service._inflight
        with pytest.raises(ValueError, match="owner recovery review"):
            service.goal_action(goal["id"], "resume")
        review_failed_goal_recovery(store, goal["id"])
        resumed = service.goal_action(goal["id"], "resume")
        assert resumed["continued"] and resumed["task_id"] != started["task_id"]
        recovered_prompt = store.job(resumed["task_id"])["prompt"]
        assert "Bounded recovery plan 1" in recovered_prompt
        assert "prior side effects or completion are uncertain" in recovered_prompt
        wait_for(store, resumed["task_id"])
        history_kinds = {item["kind"] for item in store.goal_history(goal["id"])}
        assert {"goal_state_changed", "goal_task_cancelled", "goal_retry_ready"}.issubset(history_kinds)
    finally:
        release.set()
        service.close()
        store.db.close()


def test_goal_resume_adapts_failed_milestone_without_repeating_failure_details(tmp_path):
    store = Store(tmp_path / "goal-adaptive-replan.sqlite")
    prompts = []
    attempts = 0

    def failing_then_successful(prompt, _session):
        nonlocal attempts
        prompts.append(prompt)
        attempts += 1
        if attempts == 1:
            raise RuntimeError("synthetic provider failure detail that must not enter recovery context")
        return "Synthetic recovery result with evidence"

    service = TaskService(Settings(), store=store, executor=failing_then_successful)
    try:
        goal = service.create_goal("Recover one bounded milestone", ["Verify the requested local result"], request_limit=8, token_limit=4000)
        first = service.goal_action(goal["id"], "start")
        wait_for(store, first["task_id"])
        # A terminal database state can precede the worker returning.
        deadline = time.monotonic() + 3
        while True:
            with service._inflight_lock:
                if first["task_id"] not in service._inflight:
                    break
            assert time.monotonic() < deadline, "synthetic goal worker did not stop"
            time.sleep(0.01)
        failed = store.get_goal(goal["id"])
        assert failed["steps"][0]["task_state"] == "failed"
        assert failed["steps"][0].get("replan_count", 0) == 0

        with pytest.raises(ValueError, match="owner recovery review"):
            service.goal_action(goal["id"], "resume")
        review_failed_goal_recovery(store, goal["id"])
        resumed = service.goal_action(goal["id"], "resume")
        second_prompt = store.db.execute("SELECT prompt FROM jobs WHERE id=?", (resumed["task_id"],)).fetchone()["prompt"]
        assert "Bounded recovery plan 1" in second_prompt
        assert "previous milestone execution failed" in second_prompt
        assert "Keep the original acceptance criteria unchanged" in second_prompt
        assert "synthetic provider failure detail" not in second_prompt
        wait_for(store, resumed["task_id"])
        recovered = store.get_goal(goal["id"])
        assert recovered["steps"][0]["task_state"] == "completed"
        assert recovered["steps"][0]["replan_count"] == 1
        assert recovered["steps"][0]["prior_job_ids"] == [first["task_id"]]
        assert "Work only on this milestone: Verify the requested local result" in prompts[0]
        assert len(prompts) == 2
    finally:
        service.close()
        store.db.close()


def test_failed_goal_recovery_review_survives_restart_without_automatic_retry(tmp_path):
    path = tmp_path / "goal-reviewed-recovery.sqlite"
    store = Store(path)
    goal = store.create_goal("Review local recovery", ["Verify the local result"], request_limit=5, token_limit=4000)
    store.set_goal_state(goal["id"], "active")
    failed_job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(failed_job)
    assert store.finish_running_job(failed_job, "failed", error="private fixture detail")
    proposal = store.goal_recovery_proposal(goal["id"], 0)
    assert proposal["job_id"] == failed_job and proposal["task_state"] == "failed"
    assert proposal["attempts"] == 1 and proposal["retry_available"] is True
    assert proposal["execution_started"] is True
    assert "private fixture detail" not in json.dumps(proposal)
    with pytest.raises(ValueError, match="owner recovery review"):
        store.reset_goal_step(goal["id"], 0)
    with pytest.raises(ValueError, match="changed"):
        store.review_goal_recovery(goal["id"], 0, proposal["step_id"], failed_job,
                                   "0" * 64, "Checked the failed task and its local effects.")
    store.review_goal_recovery(goal["id"], 0, proposal["step_id"], failed_job,
                               proposal["proposal_sha256"], "Checked the failed task and its local effects.")
    assert store.get_goal(goal["id"])["steps"][0]["recovery_review"]["job_id"] == failed_job
    assert store.reserve_token_budget(goal["id"], 1)
    with pytest.raises(ValueError, match="owner recovery review"):
        store.reset_goal_step(goal["id"], 0)
    refreshed = store.goal_recovery_proposal(goal["id"], 0)
    assert refreshed["proposal_sha256"] != proposal["proposal_sha256"]
    store.review_goal_recovery(goal["id"], 0, refreshed["step_id"], failed_job,
                               refreshed["proposal_sha256"], "Rechecked the changed allowance and saved task effects.")
    assert store.get_goal(goal["id"])["steps"][0]["recovery_review"]["review_count"] == 2
    store.db.close()

    reopened = Store(path)
    service = TaskService(Settings(), store=reopened, executor=lambda _prompt, _session: "Synthetic recovered result")
    try:
        service._recover_goal_execution()
        assert reopened.get_goal(goal["id"])["steps"][0]["job_id"] == failed_job
        assert len([job for job in reopened.jobs(100) if json.loads(job["policy_json"] or "{}").get("goal_id") == goal["id"]]) == 1
        resumed = service.goal_action(goal["id"], "start")
        assert resumed["task_id"] != failed_job
        assert wait_for(reopened, resumed["task_id"])["state"] == "completed"
        current = reopened.get_goal(goal["id"])
        assert current["steps"][0]["prior_job_ids"] == [failed_job]
        assert "recovery_review" not in current["steps"][0]
        assert "private fixture detail" not in reopened.job(resumed["task_id"])["prompt"]
        assert "Checked the failed task" not in reopened.job(resumed["task_id"])["prompt"]
        assert current["request_budget"]["used"] <= current["request_budget"]["limit_count"]
    finally:
        service.close()
        reopened.db.close()


def test_interrupted_goal_pauses_exact_milestone_and_requires_fresh_review(tmp_path, monkeypatch):
    path = tmp_path / "interrupted-goal.sqlite"
    store = Store(path)
    goal = store.create_goal("Review restart", ["Verify local output", "Review dependent output"],
                             request_limit=5, token_limit=4000)
    store.set_goal_state(goal["id"], "active")
    job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(job)
    step = store.get_goal(goal["id"])["steps"][0]
    assert store.recover_orphaned_jobs() == 0
    assert store.pause_interrupted_goal_job(goal["id"], 0, "wrong-step", job) == []
    assert store.get_goal(goal["id"])["state"] == "active"
    service = TaskService(Settings(), store=store, executor=lambda *_: pytest.fail("recovery must not execute"))
    monkeypatch.setattr(service, "start", lambda: None)
    try:
        service._recover_goal_execution()
        paused = store.get_goal(goal["id"])
        assert paused["state"] == "paused" and paused["steps"][0]["job_id"] == job
        assert paused["steps"][1]["job_id"] is None
        assert paused["steps"][0]["id"] == step["id"]
        service._recover_goal_execution()
        assert len([e for e in store.goal_history(goal["id"]) if e["kind"] == "goal_restart_review_required"]) == 1
        proposal = store.goal_recovery_proposal(goal["id"], 0)
        assert proposal["failure_category"] == "interrupted_restart"
        with pytest.raises(ValueError, match="owner recovery review"):
            service.goal_action(goal["id"], "resume")
        store.review_goal_recovery(goal["id"], 0, proposal["step_id"], job, proposal["proposal_sha256"],
                                   "Checked the saved task and any effects before retry.")
        resumed = service.goal_action(goal["id"], "resume")
        assert resumed["task_id"] != job
        current = store.get_goal(goal["id"])
        assert current["steps"][0]["prior_job_ids"] == [job]
        assert current["steps"][1]["job_id"] is None
    finally:
        service.close()
        store.db.close()


@pytest.mark.parametrize("state,error,clear_started,category", [
    ("cancelled", "private cancellation detail", False, "cancelled"),
    ("failed", "goal milestone repeats an accepted criterion", False, "duplicate_criterion"),
    ("failed", "task deadline exceeded", False, "deadline"),
    ("failed", "interrupted by process restart", False, "interrupted_restart"),
    ("failed", "private provider failure detail", True, "not_recorded_started"),
    ("failed", "private provider failure detail", False, "execution_failed"),
])
def test_goal_recovery_classifies_only_fixed_local_outcomes_without_error_text(
        tmp_path, state, error, clear_started, category):
    store = Store(tmp_path / "goal-recovery-categories.sqlite")
    try:
        goal = store.create_goal("Review local result", ["Verify fixture output"])
        store.set_goal_state(goal["id"], "active")
        job_id = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(job_id)
        assert store.finish_running_job(job_id, state, error=error)
        if clear_started:
            store.db.execute("UPDATE jobs SET started=NULL WHERE id=?", (job_id,))
        proposal = store.goal_recovery_proposal(goal["id"], 0)
        assert proposal["failure_category"] == category
        assert error not in json.dumps(proposal)
        assert proposal["proposal_sha256"]
        if category == "duplicate_criterion":
            assert proposal["retry_available"] is False
        if category == "deadline":
            assert "timeout does not prove" in proposal["next_step"]
        if category == "interrupted_restart":
            assert "restart does not prove" in proposal["next_step"]
    finally:
        store.db.close()


@pytest.mark.parametrize("goal_state", ["active", "paused"])
@pytest.mark.parametrize("allowance", ["requests", "tokens"])
def test_exhausted_allowance_preserves_exact_failed_milestone_before_retry(tmp_path, goal_state, allowance):
    path = tmp_path / f"goal-retry-{goal_state}-{allowance}.sqlite"
    store = Store(path)
    service = TaskService(Settings(), store=store, executor=lambda *_args: pytest.fail("exhausted retry must not dispatch"))
    try:
        goal = store.create_goal("Review a failed local result", ["Check the saved fixture"],
                                 request_limit=2, token_limit=100)
        store.set_goal_state(goal["id"], "active")
        failed_job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(failed_job)
        assert store.finish_running_job(failed_job, "failed", error="synthetic local failure")
        if goal_state == "paused":
            store.set_goal_state(goal["id"], "paused")
        reviewed = review_failed_goal_recovery(store, goal["id"])
        assert reviewed["retry_available"] is True
        if allowance == "requests":
            assert store.reserve_request_budget(goal["id"])
            assert store.reserve_request_budget(goal["id"])
        else:
            assert store.reserve_token_budget(goal["id"], 100)
        fresh = store.goal_recovery_proposal(goal["id"], 0)
        assert fresh["retry_available"] is False
        assert fresh["proposal_sha256"] != reviewed["proposal_sha256"]
        assert "allowance is exhausted" in fresh["next_step"]
        before = store.get_goal(goal["id"])
        with pytest.raises(ValueError, match="goal allowance exhausted"):
            service.goal_action(goal["id"], "start" if goal_state == "active" else "resume")
        after = store.get_goal(goal["id"])
        assert after["state"] == goal_state
        assert after["steps"] == before["steps"]
        assert after["history"] == before["history"]
        assert after["steps"][0]["job_id"] == failed_job
        assert after["steps"][0]["recovery_review"]["proposal_sha256"] == reviewed["proposal_sha256"]
        assert len([job for job in store.jobs(100) if json.loads(job["policy_json"] or "{}").get("goal_id") == goal["id"]]) == 1
    finally:
        service.close()
        store.db.close()

    reopened = Store(path)
    try:
        assert reopened.get_goal(goal["id"])["steps"][0]["job_id"] == failed_job
        assert reopened.get_goal(goal["id"])["steps"][0].get("replan_count", 0) == 0
    finally:
        reopened.db.close()


@pytest.mark.parametrize("goal_state", ["active", "paused"])
def test_allowance_exhausted_between_reviewed_reset_and_queue_restores_failed_binding(tmp_path, goal_state):
    path = tmp_path / f"goal-retry-queue-race-{goal_state}.sqlite"
    store = Store(path)
    service = TaskService(Settings(), store=store, executor=lambda *_args: pytest.fail("blocked retry must not dispatch"))
    try:
        goal = store.create_goal("Retain the exact failed task", ["Check local evidence"],
                                 request_limit=1, token_limit=100)
        store.set_goal_state(goal["id"], "active")
        failed_job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(failed_job)
        assert store.finish_running_job(failed_job, "failed", error="synthetic local failure")
        if goal_state == "paused":
            store.set_goal_state(goal["id"], "paused")
        reviewed = review_failed_goal_recovery(store, goal["id"])
        original_queue = service._queue_goal_step

        def exhaust_before_queue(current_goal):
            assert store.reserve_request_budget(goal["id"])
            return original_queue(current_goal)

        service._queue_goal_step = exhaust_before_queue
        with pytest.raises(ValueError, match="goal allowance exhausted"):
            service.goal_action(goal["id"], "start" if goal_state == "active" else "resume")
        stopped = store.get_goal(goal["id"])
        step = stopped["steps"][0]
        assert stopped["state"] == "paused"
        assert step["job_id"] == failed_job and step["state"] == "running"
        assert step["recovery_review"]["proposal_sha256"] == reviewed["proposal_sha256"]
        assert step.get("replan_count", 0) == 0 and not step.get("prior_job_ids")
        assert step["task_state"] == "failed"
        assert len([job for job in store.jobs(100) if json.loads(job["policy_json"] or "{}").get("goal_id") == goal["id"]]) == 1
        assert [event["kind"] for event in stopped["history"]].count("goal_retry_aborted") == 1
    finally:
        service.close()
        store.db.close()

    reopened = Store(path)
    recovered = TaskService(Settings(), store=reopened, executor=lambda *_args: pytest.fail("restart must not retry"))
    try:
        recovered._recover_goal_execution()
        assert reopened.get_goal(goal["id"])["steps"][0]["job_id"] == failed_job
        assert reopened.get_goal(goal["id"])["state"] == "paused"
    finally:
        recovered.close()
        reopened.db.close()


def test_failed_retry_restoration_cannot_replace_a_newly_queued_job(tmp_path):
    store = Store(tmp_path / "goal-retry-restore-guard.sqlite")
    try:
        goal = store.create_goal("Retain a concurrent retry", ["Check local evidence"],
                                 request_limit=3, token_limit=100)
        store.set_goal_state(goal["id"], "active")
        failed_job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(failed_job)
        assert store.finish_running_job(failed_job, "failed", error="synthetic local failure")
        review_failed_goal_recovery(store, goal["id"])
        failed_step = store.get_goal(goal["id"])["steps"][0]
        prepared_step = store.reset_goal_step(goal["id"], 0)["steps"][0]
        queued_job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert not store.restore_goal_failed_retry(goal["id"], 0, failed_step, prepared_step)
        assert not store.pause_unqueued_goal_retry_after_restart(goal["id"], 0)
        current = store.get_goal(goal["id"])
        assert current["state"] == "active" and current["steps"][0]["job_id"] == queued_job
        assert current["steps"][0]["prior_job_ids"] == [failed_job]
        assert not any(event["kind"] == "goal_retry_aborted" for event in current["history"])
    finally:
        store.db.close()


def test_restart_pauses_prepared_retry_without_dispatch_until_explicit_resume(tmp_path):
    path = tmp_path / "goal-interrupted-retry.sqlite"
    store = Store(path)
    goal = store.create_goal("Recover a local failed result", ["Check exact local evidence"],
                             request_limit=3, token_limit=1000)
    store.set_goal_state(goal["id"], "active")
    failed_job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(failed_job)
    assert store.finish_running_job(failed_job, "failed", error="synthetic local failure")
    review = review_failed_goal_recovery(store, goal["id"])
    prepared = store.reset_goal_step(goal["id"], 0)
    assert prepared["steps"][0]["job_id"] is None
    assert prepared["steps"][0]["prior_job_ids"] == [failed_job]
    store.db.close()

    reopened = Store(path)
    service = TaskService(Settings(), store=reopened,
                          executor=lambda *_args: pytest.fail("startup must not dispatch an interrupted retry"))
    try:
        service._recover_goal_execution()
        saved = reopened.get_goal(goal["id"])
        assert saved["state"] == "paused"
        assert saved["steps"][0]["job_id"] == failed_job
        assert saved["steps"][0].get("prior_job_ids", []) == []
        assert saved["steps"][0]["recovery_review"]["proposal_sha256"] == review["proposal_sha256"]
        assert saved["steps"][0]["task_state"] == "failed"
        assert [event["kind"] for event in saved["history"]].count("goal_retry_interrupted") == 1
        service._recover_goal_execution()
        assert [event["kind"] for event in reopened.goal_history(goal["id"])].count("goal_retry_interrupted") == 1
        assert len([job for job in reopened.jobs(100) if json.loads(job["policy_json"] or "{}").get("goal_id") == goal["id"]]) == 1
        assert reopened.pause_unqueued_goal_retry_after_restart(goal["id"], 0) is False
    finally:
        service.close()
        reopened.db.close()

    resumed_store = Store(path)
    resumed_service = TaskService(Settings(), store=resumed_store,
                                  executor=lambda *_args: "Synthetic owner-resumed result")
    try:
        resumed = resumed_service.goal_action(goal["id"], "resume")
        assert resumed["task_id"] != failed_job
        assert wait_for(resumed_store, resumed["task_id"])["state"] == "completed"
        assert resumed_store.get_goal(goal["id"])["steps"][0]["prior_job_ids"] == [failed_job]
        raw = json.loads(resumed_store.db.execute("SELECT steps_json FROM goals WHERE id=?", (goal["id"],)).fetchone()[0])
        assert "_retry_restore" not in raw[0]
    finally:
        resumed_service.close()
        resumed_store.db.close()


@pytest.mark.parametrize("field,value", [("job_id", "invalid"), ("state", [])])
def test_malformed_durable_retry_marker_pauses_without_dispatch_or_resume(tmp_path, field, value):
    path = tmp_path / "goal-malformed-retry-marker.sqlite"
    store = Store(path)
    goal = store.create_goal("Review exact local failure", ["Check saved evidence"],
                             request_limit=3, token_limit=1000)
    store.set_goal_state(goal["id"], "active")
    failed_job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(failed_job)
    assert store.finish_running_job(failed_job, "failed", error="synthetic local failure")
    review_failed_goal_recovery(store, goal["id"])
    store.reset_goal_step(goal["id"], 0)
    steps = json.loads(store.db.execute("SELECT steps_json FROM goals WHERE id=?", (goal["id"],)).fetchone()[0])
    marker = steps[0]["_retry_restore"]
    assert "prompt" not in marker and "result" not in marker
    assert marker["recovery_review"]["job_id"] == failed_job
    marker[field] = value
    store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
    store.db.commit()
    store.db.close()

    reopened = Store(path)
    service = TaskService(Settings(), store=reopened,
                          executor=lambda *_args: pytest.fail("malformed retry must not dispatch"))
    try:
        service._recover_goal_execution()
        saved = reopened.get_goal(goal["id"])
        assert saved["state"] == "paused" and saved["steps"][0]["job_id"] is None
        assert saved["steps"][0]["prior_job_ids"] == [failed_job]
        with pytest.raises(ValueError, match="retry checkpoint is invalid"):
            service.goal_action(goal["id"], "resume")
        assert reopened.get_goal(goal["id"])["state"] == "paused"
        assert len([job for job in reopened.jobs(100) if json.loads(job["policy_json"] or "{}").get("goal_id") == goal["id"]]) == 1
    finally:
        service.close()
        reopened.db.close()


def test_goal_retry_exhaustion_preserves_paused_checkpoint_and_prior_jobs(tmp_path):
    store = Store(tmp_path / "goal-retry-stop.sqlite")
    service = TaskService(Settings(), store=store,
                          executor=lambda *_args: pytest.fail("exhausted goal must not dispatch"))
    try:
        goal = service.create_goal("Synthetic bounded recovery", ["Check local evidence"],
                                   request_limit=8, token_limit=4000)
        store.set_goal_state(goal["id"], "active")
        attempts = []
        for index in range(3):
            task_id = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
            attempts.append(task_id)
            assert store.claim_job(task_id)
            assert store.finish_running_job(task_id, "failed", error="synthetic failure")
            if index < 2:
                review_failed_goal_recovery(store, goal["id"])
                reset = store.reset_goal_step(goal["id"], 0)
                assert reset["steps"][0]["prior_job_ids"] == attempts
        paused = store.set_goal_state(goal["id"], "paused")
        assert paused["steps"][0]["job_id"] == attempts[-1]
        before = (paused["request_budget"], paused["token_budget"], paused["history"])
        with pytest.raises(ValueError, match="retry limit reached"):
            service.goal_action(goal["id"], "resume")
        current = store.get_goal(goal["id"])
        assert current["state"] == "paused" and current["steps"][0]["state"] == "running"
        assert current["steps"][0]["job_id"] == attempts[-1]
        assert current["steps"][0]["prior_job_ids"] == attempts[:-1]
        assert current["steps"][0]["attempts"] == 3
        assert (current["request_budget"], current["token_budget"], current["history"]) == before
        assert all(store.job(task_id)["state"] == "failed" for task_id in attempts)
        reopened = Store(store.path)
        try:
            persisted = reopened.get_goal(goal["id"])
            assert persisted["state"] == "paused"
            assert persisted["steps"][0]["job_id"] == attempts[-1]
            assert persisted["steps"][0]["prior_job_ids"] == attempts[:-1]
        finally:
            reopened.db.close()
    finally:
        service.close()
        store.db.close()


def test_goal_retry_waits_for_all_specialists_to_settle(tmp_path):
    store = Store(tmp_path / "goal-retry-specialists.sqlite")
    try:
        goal = store.create_goal("Synthetic specialist recovery", ["Check result"])
        store.set_goal_state(goal["id"], "active")
        root = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(root)
        child = store.create_job("Synthetic specialist", parent_job_id=root)
        assert store.finish_running_job(root, "failed", error="synthetic failure")
        with pytest.raises(ValueError, match="specialist tasks must settle"):
            store.reset_goal_step(goal["id"], 0)
        assert store.get_goal(goal["id"])["steps"][0]["job_id"] == root
        assert store.cancel_job(child)
        review_failed_goal_recovery(store, goal["id"])
        reset = store.reset_goal_step(goal["id"], 0)
        assert reset["steps"][0]["prior_job_ids"] == [root]
        assert reset["steps"][0]["job_id"] is None
    finally:
        store.db.close()


def test_goal_third_failed_run_durably_pauses_real_worker(tmp_path):
    store = Store(tmp_path / "goal-worker-retry-stop.sqlite")
    attempts = []

    def failing_executor(prompt, _session):
        attempts.append(prompt)
        raise RuntimeError("private synthetic failure detail")

    service = TaskService(Settings(), store=store, executor=failing_executor)
    try:
        goal = service.create_goal("Bounded local worker recovery", ["Check the fixture"],
                                   request_limit=8, token_limit=4000)
        ids = []
        for index in range(3):
            task_id = service.goal_action(goal["id"], "start")["task_id"]
            ids.append(task_id)
            assert wait_for(store, task_id)["state"] == "failed"
            deadline = time.monotonic() + 3
            current = store.get_goal(goal["id"])
            expected = "paused"
            while time.monotonic() < deadline and current["state"] != expected:
                time.sleep(0.01)
                current = store.get_goal(goal["id"])
            assert current["state"] == expected
            if index < 2:
                review_failed_goal_recovery(store, goal["id"])
        assert len(set(ids)) == 3 and len(attempts) == 3
        assert current["steps"][0]["job_id"] == ids[-1]
        assert current["steps"][0]["prior_job_ids"] == ids[:-1]
        assert current["steps"][0]["attempts"] == 3
        assert [item["kind"] for item in current["history"]].count("goal_retry_limit_reached") == 1
        assert all("private synthetic failure detail" not in item["detail"] for item in current["history"])
        with pytest.raises(ValueError, match="retry limit reached"):
            service.goal_action(goal["id"], "resume")
        assert store.get_goal(goal["id"])["state"] == "paused"
        reopened = Store(store.path)
        try:
            assert reopened.get_goal(goal["id"])["state"] == "paused"
        finally:
            reopened.db.close()
    finally:
        service.close()
        store.db.close()


def test_exhausted_goal_stops_only_its_owned_specialists(tmp_path):
    store = Store(tmp_path / "goal-owned-specialist-stop.sqlite")
    try:
        goal = store.create_goal("Local owned task tree", ["Check the result"])
        store.set_goal_state(goal["id"], "active")
        for _ in range(2):
            root = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
            assert store.claim_job(root)
            assert store.finish_running_job(root, "failed", error="synthetic failure")
            review_failed_goal_recovery(store, goal["id"])
            store.reset_goal_step(goal["id"], 0)
        root = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(root)
        owned_child = store.create_job("Owned synthetic specialist", parent_job_id=root)
        unrelated = store.create_job("Unrelated queued task")
        current_step = store.get_goal(goal["id"])["steps"][0]
        forged = store.create_job("Unbound synthetic task", policy={"goal_id": goal["id"], "goal_step_id": current_step["id"]})
        assert store.claim_job(forged) is False
        assert store.finish_running_job(root, "failed", error="synthetic failure")
        assert store.pause_exhausted_goal_after_job(unrelated) == []
        assert store.pause_exhausted_goal_after_job(forged) == []
        assert store.pause_exhausted_goal_after_job(root) == [owned_child]
        assert store.job(owned_child)["state"] == "cancelled"
        assert store.job(unrelated)["state"] == "queued"
        assert store.get_goal(goal["id"])["state"] == "paused"
        assert store.pause_exhausted_goal_after_job(root) == []
        assert [item["kind"] for item in store.goal_history(goal["id"])].count("goal_retry_limit_reached") == 1
    finally:
        store.db.close()


@pytest.mark.parametrize("third_settled_before_restart", [False, True])
def test_startup_reconciles_exhausted_goal_without_replaying_work(tmp_path, third_settled_before_restart):
    path = tmp_path / f"goal-exhausted-restart-{third_settled_before_restart}.sqlite"
    store = Store(path)
    goal = store.create_goal("Recover the exact final attempt", ["Check local evidence"],
                             request_limit=8, token_limit=4000)
    store.set_goal_state(goal["id"], "active")
    prior = []
    for _ in range(2):
        old = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(old)
        assert store.finish_running_job(old, "failed", error="synthetic failure")
        prior.append(old)
        review_failed_goal_recovery(store, goal["id"])
        store.reset_goal_step(goal["id"], 0)
    final_id = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(final_id)
    child = store.create_job("Synthetic child whose state is uncertain", parent_job_id=final_id,
                             delegation_role="Reviewer")
    assert store.delegations(final_id)[0]["state"] == "running"
    if third_settled_before_restart:
        assert store.finish_running_job(final_id, "failed", error="private synthetic failure")
    store.db.close()

    recovered = Store(path)
    service = TaskService(Settings(), store=recovered,
                          executor=lambda *_args: pytest.fail("startup must not replay exhausted work"))
    try:
        assert recovered.get_goal(goal["id"])["state"] == "active"
        assert recovered.job(final_id)["state"] == "failed"
        assert recovered.job(child)["state"] == "cancelled"
        service.start()
        deadline = time.monotonic() + 3
        current = recovered.get_goal(goal["id"])
        while time.monotonic() < deadline and current["state"] != "paused":
            time.sleep(0.01)
            current = recovered.get_goal(goal["id"])
        assert current["state"] == "paused"
        assert current["steps"][0]["job_id"] == final_id
        assert current["steps"][0]["prior_job_ids"] == prior
        assert current["steps"][0]["attempts"] == 3
        assert [item["kind"] for item in current["history"]].count("goal_retry_limit_reached") == 1
        assert all("private synthetic failure" not in item["detail"] for item in current["history"])
        with pytest.raises(ValueError, match="retry limit reached"):
            service.goal_action(goal["id"], "resume")
        service._recover_goal_execution()
        assert [item["kind"] for item in recovered.goal_history(goal["id"])].count("goal_retry_limit_reached") == 1
        assert recovered.job(child)["state"] == "cancelled"
        assert recovered.delegations(final_id)[0]["state"] == "cancelled"
    finally:
        service.close()
        recovered.db.close()


def test_nonexhausted_goal_restart_cancels_orphaned_children_without_retry(tmp_path):
    path = tmp_path / "goal-orphaned-child-restart.sqlite"
    store = Store(path)
    goal = store.create_goal("Review interrupted local work", ["Check the local result"],
                             request_limit=8, token_limit=4000)
    store.set_goal_state(goal["id"], "active")
    root = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
    assert store.claim_job(root)
    child = store.create_job("Synthetic specialist", parent_job_id=root, delegation_role="Reviewer")
    grandchild = store.create_job("Synthetic nested specialist", parent_job_id=child, delegation_role="Verifier")
    assert store.delegations(root)[0]["state"] == "running"
    assert store.delegations(child)[0]["state"] == "running"
    before_budget = (store.request_budget(goal["id"]), store.token_budget(goal["id"]))
    store.db.close()

    recovered = Store(path)
    service = TaskService(Settings(), store=recovered,
                          executor=lambda *_args: pytest.fail("orphaned child must not execute"))
    try:
        assert recovered.job(root)["state"] == "failed"
        service.start()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and recovered.get_goal(goal["id"])["state"] != "paused":
            time.sleep(0.01)
        assert [recovered.job(job_id)["state"] for job_id in (child, grandchild)] == ["cancelled", "cancelled"]
        assert recovered.delegations(root)[0]["state"] == "cancelled"
        assert recovered.delegations(child)[0]["state"] == "cancelled"
        assert recovered.get_goal(goal["id"])["state"] == "paused"
        assert recovered.goal_recovery_proposal(goal["id"], 0)["failure_category"] == "interrupted_restart"
        assert recovered.get_goal(goal["id"])["steps"][0]["job_id"] == root
        assert (recovered.request_budget(goal["id"]), recovered.token_budget(goal["id"])) == before_budget
        assert not any(row["id"] not in {root, child, grandchild} for row in recovered.jobs())
    finally:
        service.close()
        recovered.db.close()


def test_goal_child_claim_checks_current_goal_state_even_while_parent_runs(tmp_path):
    store = Store(tmp_path / "paused-goal-child.sqlite")
    try:
        goal = store.create_goal("Pause before specialist claim", ["Review local evidence"],
                                 request_limit=4, token_limit=2000)
        store.set_goal_state(goal["id"], "active")
        root = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(root)
        child = store.create_job("Queued specialist", parent_job_id=root, delegation_role="Reviewer")
        before_budget = (store.request_budget(goal["id"]), store.token_budget(goal["id"]))
        # Model the small crash window before the pause transaction settles
        # its already-running root; a child must still recheck the goal.
        with store.db:
            store.db.execute("UPDATE goals SET state='paused' WHERE id=?", (goal["id"],))
        assert store.job(root)["state"] == "running"
        assert not store.claim_job(child)
        assert store.job(child)["state"] == "cancelled"
        assert store.delegations(root)[0]["state"] == "cancelled"
        assert (store.request_budget(goal["id"]), store.token_budget(goal["id"])) == before_budget
    finally:
        store.db.close()


def test_goal_queued_checkpoint_recovers_after_service_restart_without_duplicate_job(tmp_path):
    path = tmp_path / "goal-restart.sqlite"
    first_store = Store(path)
    goal = first_store.create_goal("Restart recovery", ["Complete the retained step"], request_limit=8, token_limit=4000)
    first_store.set_goal_state(goal["id"], "active")
    queued_id = first_store.queue_goal_step(goal["id"], 0, {"mode": "FREE", "allow_paid": False, "max_cost_usd": 0, "tool_policy": "ask", "request_budget_id": goal["id"]})
    first_store.db.close()

    recovered_store = Store(path)
    service = TaskService(Settings(), store=recovered_store, executor=lambda _prompt, _session: "Synthetic recovered result")
    try:
        resumed = service.goal_action(goal["id"], "resume")
        assert resumed["task_id"] == queued_id and resumed["continued"] is False
        wait_for(recovered_store, queued_id)
        assert len([row for row in recovered_store.jobs(100) if row["policy_json"] and json.loads(row["policy_json"]).get("goal_id") == goal["id"]]) == 1
    finally:
        service.close()
        recovered_store.db.close()


def test_goal_startup_reconciles_success_before_next_milestone_was_queued(tmp_path):
    path = tmp_path / "goal-transition-gap.sqlite"
    store = Store(path)
    goal = store.create_goal("Recover automatic continuation", ["First bounded step", "Second bounded step"], request_limit=8, token_limit=4000)
    store.set_goal_state(goal["id"], "active")
    first_id = store.queue_goal_step(goal["id"], 0, {"mode": "FREE", "allow_paid": False, "max_cost_usd": 0, "tool_policy": "ask", "request_budget_id": goal["id"]})
    assert store.finish_job(first_id, "completed", result="Synthetic completed result")
    assert store.advance_goal_after_completed_job(first_id)["current_step"] == 0
    accepted = accept_saved(store, goal["id"], 0, "Owner verified the synthetic result.",
                            goal["steps"][0]["criterion_ids"])
    assert accepted["current_step"] == 1 and accepted["steps"][1]["job_id"] is None
    store.db.close()

    recovered = Store(path)
    service = TaskService(Settings(), store=recovered, executor=lambda _prompt, _session: "Synthetic recovered result")
    try:
        service.start()
        deadline = time.monotonic() + 3
        current = recovered.get_goal(goal["id"])
        while time.monotonic() < deadline and (current["current_step"] != 1 or not current["steps"][1]["job_id"]):
            time.sleep(0.01)
            current = recovered.get_goal(goal["id"])
        assert current["steps"][0]["state"] == "accepted"
        second_id = current["steps"][1]["job_id"]
        assert second_id and second_id != first_id
        wait_for(recovered, second_id)
        assert len([row for row in recovered.jobs(100) if row["policy_json"] and json.loads(row["policy_json"]).get("goal_id") == goal["id"]]) == 2
    finally:
        service.close()
        recovered.db.close()


def test_legacy_checkpoint_cannot_queue_or_claim_next_step_without_prior_owner_evidence(tmp_path):
    store = Store(tmp_path / "legacy-goal-evidence-gate.sqlite")
    try:
        goal = store.create_goal("Synthetic older checkpoint", ["First result", "Second result"])
        store.set_goal_state(goal["id"], "active")
        first = store.queue_goal_step(goal["id"], 0, {"mode": "FREE"})
        assert store.finish_job(first, "completed", result="Synthetic completed result")
        settled = store.advance_goal_after_completed_job(first)
        assert settled["steps"][0]["state"] == "completed"
        # Simulate an older database snapshot whose cursor advanced before
        # the owner had reviewed the preceding result.
        store.db.execute("UPDATE goals SET current_step=1 WHERE id=?", (goal["id"],))
        store.db.commit()
        with pytest.raises(ValueError, match="owner evidence is required"):
            store.queue_goal_step(goal["id"], 1, {"mode": "FREE"})
        second = store.create_job("Synthetic stale queued milestone", policy={
            "goal_id": goal["id"], "goal_step_id": settled["steps"][1]["id"]})
        steps = store.get_goal(goal["id"])["steps"]
        steps[1].update({"state": "running", "job_id": second})
        store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
        store.db.commit()
        assert store.claim_job(second) is False
        assert store.job(second)["state"] == "cancelled"
    finally:
        store.db.close()


def test_goal_continuation_policy_failure_is_visible_and_resumes_explicitly(tmp_path):
    store = Store(tmp_path / "goal-policy-change.sqlite")
    calls = {"count": 0}

    def current_settings():
        calls["count"] += 1
        if calls["count"] > 1:
            raise RuntimeError("synthetic policy reload failure must not be persisted")
        return Settings()

    service = TaskService(Settings(), store=store, settings_provider=current_settings,
                          executor=lambda _prompt, _session: "Synthetic milestone completed")
    try:
        goal = service.create_goal("Policy retry", ["First bounded step", "Second bounded step"])
        started = service.goal_action(goal["id"], "start")
        wait_for(store, started["task_id"])
        current = store.get_goal(goal["id"])
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and current["steps"][0]["state"] != "completed":
            time.sleep(0.01)
            current = store.get_goal(goal["id"])
        assert current["current_step"] == 0 and current["steps"][1]["job_id"] is None
        accepted = accept_current(service, goal["id"], "Owner checked the first synthetic result.",
                                       current["steps"][0]["criterion_ids"], step_index=0)
        assert accepted["continuation_blocked"] is True and accepted["continued"] is False
        current = store.get_goal(goal["id"])
        history = store.goal_history(goal["id"])
        assert current["state"] == "paused"
        assert current["current_step"] == 1
        assert current["steps"][1]["state"] == "pending" and current["steps"][1]["job_id"] is None
        assert [item["kind"] for item in history].count("goal_continuation_blocked") == 1
        assert all("synthetic policy reload failure" not in item["detail"] for item in history)

        service.settings_provider = lambda: Settings()
        reopened = Store(store.path)
        recovered = TaskService(Settings(), store=reopened)
        try:
            recovered._recover_goal_execution()
            assert reopened.get_goal(goal["id"])["state"] == "paused"
            assert reopened.get_goal(goal["id"])["steps"][1]["job_id"] is None
            assert [item["kind"] for item in reopened.goal_history(goal["id"])].count("goal_continuation_blocked") == 1
        finally:
            recovered.close()
            reopened.db.close()
        resumed = service.goal_action(goal["id"], "resume")
        assert resumed["continued"] and resumed["task_id"] != started["task_id"]
        wait_for(store, resumed["task_id"])
        assert store.get_goal(goal["id"])["steps"][1]["task_state"] == "completed"
    finally:
        service.close()
        store.db.close()


def test_blocked_goal_cursor_pause_does_not_cancel_concurrent_queue(tmp_path):
    store = Store(tmp_path / "goal-policy-race.sqlite")
    try:
        goal = store.create_goal("Review local work", ["Check fixture"])
        active = store.set_goal_state(goal["id"], "active")
        step_id = active["steps"][0]["id"]
        assert not store.pause_blocked_goal_continuation(goal["id"], 0, str(uuid.uuid4()))
        task_id = store.queue_goal_step(goal["id"], 0, {}, expected_step_id=step_id)
        assert not store.pause_blocked_goal_continuation(goal["id"], 0, step_id)
        saved = store.get_goal(goal["id"])
        assert saved["state"] == "active" and saved["steps"][0]["job_id"] == task_id
        assert not any(item["kind"] == "goal_continuation_blocked" for item in saved["history"])
    finally:
        store.db.close()


def test_accepting_completed_milestone_does_not_resume_paused_goal_after_restart(tmp_path):
    path = tmp_path / "goal-paused-evidence.sqlite"
    store = Store(path)
    second_started = threading.Event()
    release_second = threading.Event()

    def executor(prompt, _session):
        if "Work only on this milestone: Second result" in prompt:
            second_started.set()
            release_second.wait(2)
        return "Synthetic completed milestone"

    service = TaskService(Settings(), store=store, executor=executor)
    goal = service.create_goal("Keep paused while reviewing", ["First result", "Second result"])
    started = service.goal_action(goal["id"], "start")
    wait_for(store, started["task_id"])
    deadline = time.monotonic() + 3
    current = store.get_goal(goal["id"])
    while time.monotonic() < deadline and current["steps"][0]["state"] != "completed":
        time.sleep(0.01)
        current = store.get_goal(goal["id"])
    assert current["steps"][0]["state"] == "completed"
    assert current["steps"][1]["job_id"] is None and not second_started.is_set()
    paused = service.goal_action(goal["id"], "pause")["goal"]
    assert paused["state"] == "paused"
    reviewed = accept_current(service, goal["id"], "Verified the first result while paused.",
        [current["acceptance_criteria"][0]["id"]], step_index=0)["goal"]
    assert reviewed["state"] == "paused" and reviewed["steps"][0]["state"] == "accepted"
    release_second.set()
    service.close()
    store.db.close()

    recovered = Store(path)
    resumed_service = TaskService(Settings(), store=recovered, executor=lambda _prompt, _session: "Synthetic resumed milestone")
    try:
        resumed_service.start()
        time.sleep(0.1)
        still_paused = recovered.get_goal(goal["id"])
        assert still_paused["state"] == "paused"
        assert still_paused["steps"][1]["state"] == "pending"
        assert still_paused["steps"][1]["job_id"] is None
        assert len([row for row in recovered.jobs(100) if row["policy_json"] and json.loads(row["policy_json"]).get("goal_id") == goal["id"]]) == 1

        explicit = resumed_service.goal_action(goal["id"], "resume")
        assert explicit["continued"] is True and explicit["task_id"]
        recovery_ready = recovered.get_goal(goal["id"])
        assert recovery_ready["steps"][1].get("recovery_instruction") is None
        assert "Work only on this milestone: Second result" in recovered.job(explicit["task_id"])["prompt"]
        wait_for(recovered, explicit["task_id"])
        finished = recovered.get_goal(goal["id"])
        settle_deadline = time.monotonic() + 3
        while time.monotonic() < settle_deadline and finished["steps"][1]["state"] != "completed":
            time.sleep(0.01)
            finished = recovered.get_goal(goal["id"])
        assert finished["steps"][1]["state"] == "completed"
        second_review = accept_current(resumed_service, goal["id"], "Verified the resumed second result.",
            [finished["acceptance_criteria"][1]["id"]], step_index=1)["goal"]
        assert second_review["state"] == "completed"
    finally:
        resumed_service.close()
        recovered.db.close()


def test_startup_recovers_active_goals_beyond_recent_ui_listing_limit(tmp_path):
    store = Store(tmp_path / "goal-recovery-pagination.sqlite")
    oldest_low_priority = store.create_goal("Older low priority recovery", ["Recover me"] , priority="low")
    store.set_goal_state(oldest_low_priority["id"], "active")
    for index in range(100):
        newer = store.create_goal(f"Newer high priority goal {index}", ["Bounded synthetic step"], priority="high")
        store.set_goal_state(newer["id"], "active")
    assert all(item["id"] != oldest_low_priority["id"] for item in store.goals(100))

    entered = threading.Event()
    release = threading.Event()

    def blocked_executor(_prompt, _session):
        entered.set()
        release.wait(2)
        return "Synthetic recovered result"

    service = TaskService(Settings(), store=store, executor=blocked_executor, max_workers=1)
    try:
        service.start()
        # Windows CI can take several seconds to page and durably bind 101
        # active goals; keep the recovery and worker assertions, but do not
        # confuse hosted disk/scheduler latency with a missing recovery.
        deadline = time.monotonic() + 30
        recovered = store.get_goal(oldest_low_priority["id"])
        while time.monotonic() < deadline and not recovered["steps"][0]["job_id"]:
            time.sleep(0.01)
            recovered = store.get_goal(oldest_low_priority["id"])
        assert recovered["state"] == "active" and recovered["steps"][0]["job_id"]
        assert entered.wait(10), "recovered goal was queued but its worker did not reach the executor"
    finally:
        release.set()
        service.close()
        store.db.close()


@pytest.mark.parametrize("action", ["pause", "cancel"])
def test_goal_stop_atomically_cancels_continuation_queued_after_stale_read(tmp_path, action):
    store = Store(tmp_path / f"goal-stop-race-{action}.sqlite")
    service = TaskService(Settings(), store=store, executor=lambda _prompt, _session: pytest.fail("stopped milestone must not execute"))
    goal = service.create_goal("Stop continuation race", ["First bounded step", "Second bounded step"])
    store.set_goal_state(goal["id"], "active")
    first_id = store.queue_goal_step(goal["id"], 0, {"mode": "FREE", "allow_paid": False, "max_cost_usd": 0})
    assert store.finish_job(first_id, "completed", result="Synthetic success")
    advanced = store.advance_goal_after_completed_job(first_id)
    assert advanced["current_step"] == 0 and advanced["steps"][1]["state"] == "pending"
    accepted = accept_saved(store, goal["id"], 0, "Owner verified synthetic success.",
                            advanced["steps"][0]["criterion_ids"])
    assert accepted["current_step"] == 1 and accepted["steps"][1]["job_id"] is None

    stale_read_done = threading.Event()
    continue_stop = threading.Event()
    original_get_goal = store.get_goal
    first_read = {"pending": True}

    def gated_get_goal(ident):
        value = original_get_goal(ident)
        if ident == goal["id"] and first_read["pending"]:
            first_read["pending"] = False
            stale_read_done.set()
            assert continue_stop.wait(2)
        return value

    store.get_goal = gated_get_goal
    outcome = {}
    stopper = threading.Thread(target=lambda: outcome.update(service.goal_action(goal["id"], action)))
    stopper.start()
    try:
        assert stale_read_done.wait(2)
        second_id = store.queue_goal_step(goal["id"], 1, {"mode": "FREE", "allow_paid": False, "max_cost_usd": 0})
    finally:
        continue_stop.set()
        stopper.join(2)
        store.get_goal = original_get_goal

    assert not stopper.is_alive() and "goal" in outcome
    assert outcome["goal"]["state"] == ("paused" if action == "pause" else "cancelled")
    assert store.job(second_id)["state"] == "cancelled"
    assert store.claim_job(second_id) is False
    stopped = store.get_goal(goal["id"])
    if action == "pause":
        assert stopped["steps"][1]["state"] == "pending" and stopped["steps"][1]["job_id"] is None
        assert stopped["steps"][1].get("recovery_instruction") is None
    service.close()
    store.db.close()


def test_goal_stop_after_claim_before_dispatch_prevents_executor_start(tmp_path, monkeypatch):
    store = Store(tmp_path / "goal-stop-dispatch-race.sqlite")
    executor_called = threading.Event()
    service = TaskService(Settings(), store=store, executor=lambda _prompt, _session: executor_called.set())
    goal = service.create_goal("Stop before dispatch", ["Run only if still active"])
    store.set_goal_state(goal["id"], "active")
    job_id = store.queue_goal_step(goal["id"], 0, {"mode": "FREE", "allow_paid": False, "max_cost_usd": 0})

    claimed = threading.Event()
    release_worker = threading.Event()
    original_claim = Store.claim_job

    def gated_claim(worker_store, ident):
        result = original_claim(worker_store, ident)
        if ident == job_id and result:
            claimed.set()
            assert release_worker.wait(2)
        return result

    monkeypatch.setattr(Store, "claim_job", gated_claim)
    worker = threading.Thread(target=service._run, args=(job_id,))
    worker.start()
    try:
        assert claimed.wait(2)
        stopped = service.goal_action(goal["id"], "cancel")["goal"]
        assert stopped["state"] == "cancelled"
    finally:
        release_worker.set()
        worker.join(2)

    assert not worker.is_alive()
    assert not executor_called.is_set()
    assert store.job(job_id)["state"] == "cancelled"
    service.close()
    store.db.close()


def test_goal_paid_authorisation_is_scoped_and_requires_existing_runtime_policy(tmp_path):
    store = Store(tmp_path / "goal-paid-policy.sqlite")
    service = TaskService(Settings(mode="SMART", allow_paid=True, max_cost_usd=2.0), store=store,
                          executor=lambda _prompt, _session: "synthetic")
    try:
        default_off = service.create_goal("Default off", ["Review this result"])
        denied = service.goal_action(default_off["id"], "start")
        denied_policy = json.loads(store.job(denied["task_id"])["policy_json"])
        assert denied_policy["allow_paid"] is False
        assert denied_policy["mode"] == "SMART"

        explicit = service.create_goal("Explicitly authorised", ["Review this result"], paid_authorized=True)
        allowed = service.goal_action(explicit["id"], "start")
        allowed_policy = json.loads(store.job(allowed["task_id"])["policy_json"])
        assert allowed_policy["allow_paid"] is True
        assert allowed_policy["max_cost_usd"] == 2.0
        assert store.get_goal(explicit["id"])["paid_authorized"] is True
    finally:
        service.close()
        store.db.close()


def test_startup_recovery_waits_for_live_goal_activation_before_checkpoint_review(tmp_path, monkeypatch):
    store = Store(tmp_path / "goal-live-activation.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store,
                          executor=lambda _prompt, _session: "synthetic")
    goal = service.create_goal("Review local evidence", ["Check the fixture"])
    activated = threading.Event()
    release_activation = threading.Event()
    recovery_entered = threading.Event()
    original_set_state = store.set_goal_state
    original_recover = service._recover_goal_execution
    result = []
    errors = []

    def delayed_activation(*args, **kwargs):
        saved = original_set_state(*args, **kwargs)
        activated.set()
        assert release_activation.wait(5)
        return saved

    def observed_recovery():
        recovery_entered.set()
        return original_recover()

    monkeypatch.setattr(store, "set_goal_state", delayed_activation)
    monkeypatch.setattr(service, "_recover_goal_execution", observed_recovery)

    def start_goal():
        try:
            result.append(service.goal_action(goal["id"], "start"))
        except Exception as exc:
            errors.append(exc)

    owner = threading.Thread(target=start_goal)
    try:
        owner.start()
        assert activated.wait(5)
        service.start()
        assert recovery_entered.wait(5)
        release_activation.set()
        owner.join(timeout=5)
        assert not owner.is_alive() and not errors
        assert len(result) == 1 and result[0]["task_id"]
        assert store.get_goal(goal["id"])["state"] == "active"
        assert store.get_goal(goal["id"])["steps"][0]["job_id"] == result[0]["task_id"]
    finally:
        release_activation.set()
        owner.join(timeout=5)
        service.close()
        store.db.close()


def test_explicit_goal_start_reuses_step_queued_by_recovery_race(tmp_path, monkeypatch):
    store = Store(tmp_path / "goal-start-race.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store,
                          executor=lambda _prompt, _session: "synthetic")
    try:
        goal = service.create_goal("Review local evidence", ["Check the fixture"])
        queue_step = store.queue_goal_step
        winning_job = None

        def recovery_wins_queue(ident, step_index, policy, prompt=None, expected_step_id=None, expected_checkpoint=None):
            nonlocal winning_job
            winning_job = queue_step(ident, step_index, policy, prompt, expected_step_id, expected_checkpoint)
            return queue_step(ident, step_index, policy, prompt, expected_step_id, expected_checkpoint)

        monkeypatch.setattr(store, "queue_goal_step", recovery_wins_queue)
        started = service.goal_action(goal["id"], "start")
        assert started["task_id"] == winning_job
        assert store.get_goal(goal["id"])["steps"][0]["job_id"] == winning_job
        bound_jobs = [job for job in store.jobs()
                      if json.loads(job["policy_json"]).get("goal_id") == goal["id"]]
        assert [job["id"] for job in bound_jobs] == [winning_job]
    finally:
        service.close()
        store.db.close()


def test_explicit_goal_start_reuses_step_completed_by_recovery_race(tmp_path, monkeypatch):
    store = Store(tmp_path / "goal-start-completed-race.sqlite")
    service = TaskService(Settings(mode="FREE"), store=store,
                          executor=lambda _prompt, _session: "synthetic")
    try:
        goal = service.create_goal("Review local evidence", ["Check the fixture"])
        queue_step = store.queue_goal_step
        winning_job = None

        def recovery_finishes_first(ident, step_index, policy, prompt=None, expected_step_id=None, expected_checkpoint=None):
            nonlocal winning_job
            winning_job = queue_step(ident, step_index, policy, prompt, expected_step_id, expected_checkpoint)
            assert store.claim_job(winning_job)
            assert store.finish_job(winning_job, "completed", result="synthetic evidence")
            store.advance_goal_after_completed_job(winning_job)
            return queue_step(ident, step_index, policy, prompt, expected_step_id, expected_checkpoint)

        monkeypatch.setattr(store, "queue_goal_step", recovery_finishes_first)
        started = service.goal_action(goal["id"], "start")
        assert started["task_id"] == winning_job
        current = store.get_goal(goal["id"])
        assert current["steps"][0]["state"] == "completed"
        assert current["steps"][0]["job_id"] == winning_job
        bound_jobs = [job for job in store.jobs()
                      if json.loads(job["policy_json"]).get("goal_id") == goal["id"]]
        assert [job["id"] for job in bound_jobs] == [winning_job]
    finally:
        service.close()
        store.db.close()


def test_goal_delegates_to_pinned_local_workforce_with_agent_permissions_and_shared_budget(tmp_path):
    store = Store(tmp_path / "goal-workforce.sqlite")
    service = TaskService(Settings(provider="omniroute", mode="FREE", free_models=["free-model"]), store=store)
    captured = []
    service.delegate_parallel = lambda parent, cancel, tasks: (captured.extend(tasks) or {"state": "completed", "children": [], "synthesis": "synthetic team result"})
    try:
        team_id = service.save_workforce("Goal research team", [
            {"role": "Researcher", "prompt": "Collect source evidence", "allowed_tools": ["search_text"], "model": "free-model"},
            {"role": "Analyst", "prompt": "Compare the evidence", "allowed_tools": [], "model": "free-model"},
        ], "Only use the provided synthetic project context.")
        pinned = next(team for team in store.workforce() if team["id"] == team_id)
        goal = service.create_goal("Complete a bounded research task", ["Provide two checked observations"],
                                   request_limit=8, token_limit=5000, workforce_id=team_id,
                                   workforce_revision=pinned["revision"])
        assert goal["workforce_name"] == "Goal research team"
        assert goal["workforce_revision"] == pinned["revision"]

        # A later team edit cannot silently change a saved goal's roles,
        # instructions, model, or permissions.
        changed = [dict(item, prompt="Changed after goal creation") for item in pinned["tasks"]]
        service.update_workforce(team_id, "Renamed team", changed, pinned["shared_context"], pinned["revision"])
        assert store.goal_workforce_version(team_id, pinned["revision"]) is not None
        with pytest.raises(ValueError, match="pinned by a saved Goal Mode plan"):
            store.delete_workforce(team_id)

        started = service.goal_action(goal["id"], "start")
        job = wait_for(store, started["task_id"])
        policy = json.loads(job["policy_json"])
        assert policy["request_budget_id"] == goal["id"]
        assert len(captured) == 2
        assert [item["role"] for item in captured] == ["Researcher", "Analyst"]
        assert captured[0]["allowed_tools"] == ["search_text"] and captured[1]["allowed_tools"] == []
        assert all(item["model"] == "free-model" for item in captured)
        assert all(item["agent_id"] for item in captured)
        assert all(item["workforce_id"] == team_id and item["workforce_revision"] == pinned["revision"] for item in captured)
        assert all(item["workforce_name"] == "Goal research team" for item in captured)
        assert all("Changed after goal creation" not in item["prompt"] for item in captured)
        assert all("Only use the provided synthetic project context." in item["prompt"] for item in captured)
        assert all("Goal milestone:" in item["prompt"] for item in captured)
        external_id = store.save_workforce("External team", [{"role": "Remote", "prompt": "Remote instruction", "connection_id": str(uuid.uuid4()), "model": "remote-model", "allowed_tools": []}], "")
        external_team = next(team for team in store.workforce() if team["id"] == external_id)
        with pytest.raises(ValueError, match="native Workforce agents only"):
            service.create_goal("Must not delegate remotely", ["Do the work"], workforce_id=external_id,
                                workforce_revision=external_team["revision"])
    finally:
        service.close()
        store.db.close()


def test_goal_rejects_unbounded_or_sensitive_inputs_and_caps_retries(tmp_path):
    store = Store(tmp_path / "goal-validation.sqlite")
    with pytest.raises(ValueError, match="1 to 10"):
        store.create_goal("objective", [str(i) for i in range(11)])
    synthetic_credential = "Use " + "api" + "_key=" + "sk-" + ("a" * 24)
    with pytest.raises(ValueError, match="credential"):
        store.create_goal("objective", [synthetic_credential])
    with pytest.raises(ValueError, match="token budget"):
        store.create_goal("objective", ["criterion"], token_limit=99)
    with pytest.raises(ValueError, match="boolean"):
        store.create_goal("objective", ["criterion"], paid_authorized=1)
    with pytest.raises(ValueError, match="valid saved Workforce ID and revision"):
        store.create_goal("objective", ["criterion"], workforce_id=str(uuid.uuid4()))
    high = store.create_goal("high priority", ["criterion"], "high", 2, 1000)
    low = store.create_goal("low priority", ["criterion"], "low", 2, 1000)
    store.set_goal_state(high["id"], "active")
    store.set_goal_state(low["id"], "active")
    store.queue_goal_step(low["id"], 0, {"mode": "FREE", "allow_paid": False, "max_cost_usd": 0, "tool_policy": "ask", "request_budget_id": low["id"]})
    store.queue_goal_step(high["id"], 0, {"mode": "FREE", "allow_paid": False, "max_cost_usd": 0, "tool_policy": "ask", "request_budget_id": high["id"]})
    assert [job["priority"] for job in store.queued_jobs()][:2] == [2, -1]
    assert store.reserve_request_budget(high["id"]) and store.reserve_request_budget(high["id"])
    assert not store.reserve_request_budget(high["id"])
    assert store.reserve_token_budget(high["id"], 1000)
    assert not store.reserve_token_budget(high["id"], 1)
    draft = store.create_goal("before edit", ["old criterion"], request_limit=3, token_limit=900)
    modified = store.modify_goal_draft(draft["id"], "updated objective", ["new criterion 1", "new criterion 2"], "normal", 4, 1200)
    assert modified["objective"] == "updated objective"
    assert modified["paid_authorized"] is False
    assert [item["text"] for item in modified["acceptance_criteria"]] == ["new criterion 1", "new criterion 2"]
    assert len(modified["steps"]) == 2 and modified["request_budget"]["limit_count"] == 4
    store.db.close()


def test_goal_plan_rejects_semantically_duplicate_criteria_without_mutating_a_draft(tmp_path):
    store = Store(tmp_path / "goal-duplicate-plan.sqlite")
    try:
        with pytest.raises(ValueError, match="distinct to avoid duplicate work"):
            store.create_goal("Local review", ["Inspect local evidence", "  inspect   LOCAL evidence  "])
        assert store.db.execute("SELECT COUNT(*) FROM goals").fetchone()[0] == 0
        assert store.db.execute("SELECT COUNT(*) FROM request_budgets").fetchone()[0] == 0
        draft = store.create_goal("Local review", ["Inspect local evidence", "Summarise the result"],
                                  request_limit=4, token_limit=1000)
        original = store.get_goal(draft["id"])
        with pytest.raises(ValueError, match="distinct to avoid duplicate work"):
            store.modify_goal_draft(draft["id"], "Changed objective",
                                    ["Inspect local evidence", "inspect\n local  evidence"], "high", 8, 2000)
        retained = store.get_goal(draft["id"])
        assert retained["objective"] == original["objective"]
        assert retained["steps"] == original["steps"]
        assert retained["request_budget"] == original["request_budget"]
        assert retained["token_budget"] == original["token_budget"]

        store.set_goal_state(draft["id"], "active")
        future = store.get_goal(draft["id"])["steps"][1]
        with pytest.raises(ValueError, match="distinct to avoid duplicate work"):
            store.replan_goal_step(draft["id"], 1, future["id"], None, " INSPECT local  EVIDENCE ")
        assert store.get_goal(draft["id"])["steps"][1] == future
    finally:
        store.db.close()


def test_legacy_duplicate_goal_milestone_pauses_before_dispatch_until_owner_replans(tmp_path):
    store = Store(tmp_path / "goal-legacy-duplicate.sqlite")
    executed: list[str] = []
    service = TaskService(Settings(), store=store,
                          executor=lambda prompt, _session: executed.append(prompt) or "Synthetic revised result")
    try:
        goal = service.create_goal("Review local evidence", ["Inspect first fixture", "Inspect second fixture"],
                                   request_limit=4, token_limit=1000)
        # Simulate a saved plan from before duplicate validation existed.
        criteria = goal["acceptance_criteria"]
        criteria[1]["text"] = "  INSPECT  first fixture "
        store.db.execute("UPDATE goals SET acceptance_json=? WHERE id=?", (json.dumps(criteria), goal["id"]))
        store.db.commit()
        store.set_goal_state(goal["id"], "active")
        first_id = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(first_id)
        assert store.finish_running_job(first_id, "completed", result="Synthetic first result")
        assert store.advance_goal_after_completed_job(first_id)["steps"][0]["state"] == "completed"
        budget_before = (store.request_budget(goal["id"]), store.token_budget(goal["id"]))
        reviewed = accept_current(service, goal["id"], "Owner checked the first synthetic result.",
                                       goal["steps"][0]["criterion_ids"], step_index=0)
        second_id = reviewed["task_id"]
        assert second_id and second_id != first_id
        deadline = time.monotonic() + 3
        blocked = store.get_goal(goal["id"])
        while time.monotonic() < deadline and blocked["state"] != "paused":
            time.sleep(0.01)
            blocked = store.get_goal(goal["id"])
        assert blocked["state"] == "paused"
        assert blocked["steps"][0]["state"] == "accepted"
        assert blocked["steps"][1]["job_id"] == second_id
        assert store.job(second_id)["state"] == "cancelled"
        assert store.job(second_id)["error"] == "goal milestone repeats an accepted criterion"
        assert executed == []
        assert (store.request_budget(goal["id"]), store.token_budget(goal["id"])) == budget_before
        assert any(item["kind"] == "goal_continuation_blocked" for item in blocked["history"])
        with pytest.raises(ValueError, match="owner-reviewed revision"):
            service.goal_action(goal["id"], "resume")
        unrelated = service.enqueue("Synthetic unrelated local task")
        assert wait_for(store, unrelated)["state"] == "completed"
        assert executed == ["Synthetic unrelated local task"]

        future = blocked["steps"][1]
        revised = service.goal_action(goal["id"], "replan", step_index=1,
                                      expected_step_id=future["id"], expected_job_id=second_id,
                                      revised_criterion="Inspect the distinct second fixture")
        assert revised["goal"]["state"] == "paused" and revised["task_id"] is None
        resumed = service.goal_action(goal["id"], "resume")
        assert resumed["continued"] is True and resumed["task_id"] not in {first_id, second_id}
        assert wait_for(store, resumed["task_id"])["state"] == "completed"
        assert len(executed) == 2 and "Inspect the distinct second fixture" in executed[-1]
    finally:
        service.close()
        store.db.close()


def test_goal_and_job_priority_migration_backups_legacy_data(tmp_path):
    import sqlite3

    path = tmp_path / "legacy-goal.sqlite"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE legacy(value TEXT)")
    db.execute("INSERT INTO legacy VALUES('preserve')")
    db.execute("CREATE TABLE jobs(id TEXT PRIMARY KEY, schedule_id TEXT, parent_job_id TEXT, session_id TEXT, prompt TEXT NOT NULL, state TEXT NOT NULL, result TEXT, error TEXT, attempts INTEGER NOT NULL DEFAULT 0, deadline REAL, created REAL NOT NULL, started REAL, finished REAL, updated REAL NOT NULL)")
    db.commit(); db.close()
    store = Store(path)
    try:
        backups = list(tmp_path.glob("legacy-goal.sqlite.pre-request-budget-*.bak"))
        assert len(backups) == 1
        with sqlite3.connect(backups[0]) as backup:
            assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert backup.execute("SELECT value FROM legacy").fetchone()[0] == "preserve"
            assert "priority" not in {row[1] for row in backup.execute("PRAGMA table_info(jobs)")}
        assert "priority" in {row[1] for row in store.db.execute("PRAGMA table_info(jobs)")}
        assert {"workforce_id", "workforce_revision"}.issubset({row[1] for row in store.db.execute("PRAGMA table_info(goals)")})
        assert store.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='goals'").fetchone()
    finally:
        store.db.close()


def test_goal_paid_authorisation_migration_preserves_legacy_goals_and_defaults_off(tmp_path):
    import sqlite3

    path = tmp_path / "legacy-paid-goal.sqlite"
    goal_id = "00000000-0000-0000-0000-000000000123"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE goals (id TEXT PRIMARY KEY, objective TEXT NOT NULL, acceptance_json TEXT NOT NULL, steps_json TEXT NOT NULL, priority TEXT NOT NULL, state TEXT NOT NULL, current_step INTEGER NOT NULL, created REAL NOT NULL, updated REAL NOT NULL)")
    db.execute("INSERT INTO goals VALUES (?,?,?,?,?,?,?,?,?)", (goal_id, "Legacy goal", '[{"id":"criterion-1","text":"check"}]', '[{"id":"step-1","title":"check","prompt":"check","criterion_ids":["criterion-1"],"state":"pending","job_id":null,"attempts":0}]', "normal", "draft", 0, 1.0, 1.0))
    db.commit(); db.close()

    store = Store(path)
    try:
        migrated = store.get_goal(goal_id)
        assert migrated is not None and migrated["objective"] == "Legacy goal"
        assert migrated["paid_authorized"] is False
        backups = list(tmp_path.glob("legacy-paid-goal.sqlite.pre-request-budget-*.bak"))
        assert len(backups) == 1
        with sqlite3.connect(backups[0]) as backup:
            assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert "paid_authorized" not in {row[1] for row in backup.execute("PRAGMA table_info(goals)")}
            assert "workforce_id" not in {row[1] for row in backup.execute("PRAGMA table_info(goals)")}
            assert "workforce_revision" not in {row[1] for row in backup.execute("PRAGMA table_info(goals)")}
            assert backup.execute("SELECT objective FROM goals WHERE id=?", (goal_id,)).fetchone()[0] == "Legacy goal"
    finally:
        store.db.close()


def test_goal_desktop_api_is_authenticated_and_runs_a_synthetic_end_to_end_journey(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "goal-fixture-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    server.tasks._executor = lambda _prompt, _session: "Synthetic accepted output"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}/v1/goals"
    headers = {"Authorization": "Bearer goal-fixture-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(base, timeout=2)
        assert denied.value.code == 401
        request = urllib.request.Request(base, data=json.dumps({"objective": "Synthetic API goal", "acceptance_criteria": ["Return a synthetic result"], "priority": "normal", "request_limit": 8, "token_limit": 4000, "paid_authorized": False, "workforce_id": None, "workforce_revision": None}).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=2) as response:
            goal = json.loads(response.read())["goal"]
            assert response.status == 200
        assert goal["paid_authorized"] is False
        request = urllib.request.Request(f"{base}/{goal['id']}", data=json.dumps({"action": "start"}).encode(), headers=headers, method="POST")
        with pytest.raises(urllib.error.HTTPError) as unreviewed:
            urllib.request.urlopen(request, timeout=2)
        assert unreviewed.value.code == 400
        request = urllib.request.Request(f"{base}/{goal['id']}", data=json.dumps({"action": "preview_start"}).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=2) as response:
            review = json.loads(response.read())["review"]
        request = urllib.request.Request(f"{base}/{goal['id']}", data=json.dumps({"action": "reviewed_start", "proposal_sha256": review["review_sha256"]}).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=2) as response:
            started = json.loads(response.read())
        wait_for(server.tasks.store, started["task_id"])
        goal = server.tasks.store.get_goal(goal["id"])
        review = {"action": "accept_verified", "step_index": 0,
                  "evidence": "Verified the synthetic task result.",
                  "accepted_criteria": goal["steps"][0]["criterion_ids"],
                  **accepted_result_binding(server.tasks.store, goal["id"], 0)}
        request = urllib.request.Request(f"{base}/{goal['id']}", data=json.dumps(review).encode(),
                                         headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=2) as response:
            final = json.loads(response.read())
        assert final["goal"]["state"] == "completed"
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_owner_replans_failed_and_future_milestones_without_resetting_budget_or_evidence(tmp_path):
    store = Store(tmp_path / "goal-owner-replan.sqlite")
    seen_prompts = []

    def executor(prompt, _session):
        seen_prompts.append(prompt)
        if len(seen_prompts) == 1:
            raise RuntimeError("private synthetic failure detail")
        return "Synthetic evidence-backed result"

    service = TaskService(Settings(), store=store, executor=executor)
    try:
        goal = service.create_goal("Complete a local fixture", ["Check initial state", "Check final state"],
                                   request_limit=6, token_limit=4000)
        failed_id = service.goal_action(goal["id"], "start")["task_id"]
        assert wait_for(store, failed_id)["state"] == "failed"
        paused = service.goal_action(goal["id"], "pause")["goal"]
        budget_before = (paused["request_budget"], paused["token_budget"])
        current, future = paused["steps"]

        with pytest.raises(ValueError, match="credential"):
            service.goal_action(goal["id"], "replan", step_index=1, expected_step_id=future["id"],
                                expected_job_id=None, revised_criterion="api_key=synthetic-secret")
        criterion = "Verify the saved local result"
        note = "Verify the saved local result before proceeding."
        review = service.goal_action(goal["id"], "preview_future_revision", step_index=1,
            expected_step_id=future["id"], revised_criterion=criterion, owner_note=note)["review"]
        revised_future = service.goal_action(goal["id"], "save_future_revision", step_index=1,
            expected_step_id=future["id"], revised_criterion=criterion, owner_note=note,
            proposal_sha256=review["review_sha256"])["goal"]
        assert revised_future["steps"][0]["id"] == current["id"]
        assert revised_future["steps"][1]["id"] != future["id"]
        assert revised_future["steps"][1]["criterion_ids"] != future["criterion_ids"]
        with pytest.raises(ValueError, match="changed; reload"):
            service.goal_action(goal["id"], "replan", step_index=1,
                expected_step_id=future["id"], expected_job_id=None,
                revised_criterion="Stale overwrite")

        revised = service.goal_action(goal["id"], "replan", step_index=0,
            expected_step_id=current["id"], expected_job_id=failed_id,
            revised_criterion="Check the local state without repeating work")["goal"]
        assert revised["steps"][0]["prior_job_ids"] == [failed_id]
        assert revised["steps"][0]["job_id"] is None
        assert revised["request_budget"] == budget_before[0]
        assert revised["token_budget"] == budget_before[1]
        assert store.job(failed_id)["state"] == "failed"
        assert all("private synthetic failure detail" not in event["detail"] for event in revised["history"])
        assert all("Check the local state" not in event["detail"] for event in revised["history"])

        resumed = service.goal_action(goal["id"], "resume")
        assert resumed["continued"] and resumed["task_id"] != failed_id
        assert "Check the local state without repeating work" in store.job(resumed["task_id"])["prompt"]
        assert "Do not repeat possibly completed external or irreversible work" in store.job(resumed["task_id"])["prompt"]
        assert wait_for(store, resumed["task_id"])["state"] == "completed"
        deadline = time.monotonic() + 3
        current_goal = store.get_goal(goal["id"])
        while time.monotonic() < deadline and current_goal["steps"][0]["state"] != "completed":
            time.sleep(0.01)
            current_goal = store.get_goal(goal["id"])
        assert current_goal["steps"][1]["job_id"] is None
        first_review = accept_current(service, goal["id"], "Owner checked the local fixture result.",
            current_goal["steps"][0]["criterion_ids"], step_index=0)
        final_task = first_review["task_id"]
        assert final_task and wait_for(store, final_task)["state"] == "completed"
        assert "Verify the saved local result" in store.job(final_task)["prompt"]
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            current_goal = store.get_goal(goal["id"])
            if current_goal["steps"][1]["state"] == "completed":
                break
            time.sleep(0.01)
        assert current_goal["steps"][1]["state"] == "completed"
        accept_current(service, goal["id"], "Owner checked the local fixture result.",
                            current_goal["steps"][1]["criterion_ids"], step_index=1)
        assert store.get_goal(goal["id"])["state"] == "completed"
        assert len(seen_prompts) == 3
    finally:
        service.close()
        store.db.close()


def test_owner_reorders_only_untouched_future_milestones_and_restart_keeps_order(tmp_path):
    path = tmp_path / "goal-future-order.sqlite"
    store = Store(path)
    service = TaskService(Settings(), store=store,
                          executor=lambda *_args: pytest.fail("reordering must not dispatch"))
    try:
        goal = store.create_goal("Review local milestone dependencies",
                                 ["Check the initial source", "Prepare the draft", "Publish the summary", "Check the required facts"],
                                 request_limit=8, token_limit=4000)
        store.set_goal_state(goal["id"], "active")
        current_job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        original = store.get_goal(goal["id"])
        ids = [step["id"] for step in original["steps"]]
        budget = (original["request_budget"], original["token_budget"])
        with pytest.raises(ValueError, match="changed exact permutation"):
            service.goal_action(goal["id"], "reorder_future", expected_current_step=0,
                                expected_step_ids=ids, ordered_future_step_ids=ids[1:])
        with pytest.raises(ValueError, match="changed exact permutation"):
            service.goal_action(goal["id"], "reorder_future", expected_current_step=0,
                                expected_step_ids=ids, ordered_future_step_ids=[ids[0], ids[3], ids[2]])
        reordered = service.goal_action(goal["id"], "reorder_future", expected_current_step=0,
                                        expected_step_ids=ids, ordered_future_step_ids=[ids[1], ids[3], ids[2]])
        assert reordered["continued"] is False and reordered["task_id"] is None
        checkpoint = reordered["goal"]
        assert [step["id"] for step in checkpoint["steps"]] == [ids[0], ids[1], ids[3], ids[2]]
        assert [item["text"] for item in checkpoint["acceptance_criteria"]] == [
            "Check the initial source", "Prepare the draft", "Check the required facts", "Publish the summary"]
        assert checkpoint["steps"][0]["job_id"] == current_job and checkpoint["state"] == "active"
        assert (checkpoint["request_budget"], checkpoint["token_budget"]) == budget
        assert [item["kind"] for item in checkpoint["history"]].count("goal_future_reordered") == 1
        with pytest.raises(ValueError, match="order changed"):
            service.goal_action(goal["id"], "reorder_future", expected_current_step=0,
                                expected_step_ids=ids, ordered_future_step_ids=[ids[1], ids[2], ids[3]])
    finally:
        service.close()
        store.db.close()

    reopened = Store(path)
    try:
        current = reopened.get_goal(goal["id"])
        assert [step["id"] for step in current["steps"]] == [ids[0], ids[1], ids[3], ids[2]]
        assert reopened.claim_job(current_job)
        assert reopened.finish_running_job(current_job, "completed", result="Synthetic initial evidence")
        reopened.advance_goal_after_completed_job(current_job)
        current = accept_saved(reopened, goal["id"], 0, "Owner checked the initial local source.",
                               current["steps"][0]["criterion_ids"])
        second = reopened.queue_goal_step(goal["id"], 1, {"request_budget_id": goal["id"]})
        assert "Prepare the draft" in reopened.job(second)["prompt"]
        assert reopened.claim_job(second)
        assert reopened.finish_running_job(second, "completed", result="Synthetic draft evidence")
        reopened.advance_goal_after_completed_job(second)
        current = accept_saved(reopened, goal["id"], 1, "Owner checked the prepared local draft.",
                               current["steps"][1]["criterion_ids"])
        third = reopened.queue_goal_step(goal["id"], 2, {"request_budget_id": goal["id"]})
        assert "Check the required facts" in reopened.job(third)["prompt"]
        assert reopened.get_goal(goal["id"])["steps"][0]["job_id"] == current_job
    finally:
        reopened.db.close()


def test_owner_adds_paused_prerequisite_before_next_milestone_and_resumes_in_order(tmp_path):
    path = tmp_path / "goal-prerequisite.sqlite"
    store = Store(path)
    service = TaskService(Settings(mode="FREE"), store=store,
                          executor=lambda *_args: "Synthetic prerequisite result")
    try:
        goal = store.create_goal("Review a local plan", ["Check initial source", "Publish summary", "Verify summary"],
                                 request_limit=5, token_limit=4000)
        store.set_goal_state(goal["id"], "active")
        first_job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.finish_job(first_job, "completed", result="Saved initial synthetic source")
        store.advance_goal_after_completed_job(first_job)
        accept_saved(store, goal["id"], 0, "Owner checked the saved initial source.",
                     goal["steps"][0]["criterion_ids"])
        paused = store.set_goal_state(goal["id"], "paused")
        saved_ids = [step["id"] for step in paused["steps"]]
        saved_budget = (paused["request_budget"], paused["token_budget"])

        with pytest.raises(ValueError, match="duplicate work"):
            service.goal_action(goal["id"], "insert_prerequisite", expected_current_step=1,
                expected_step_ids=saved_ids, before_step_id=saved_ids[1],
                revised_criterion="  CHECK initial  SOURCE ")
        inserted = service.goal_action(goal["id"], "insert_prerequisite", expected_current_step=1,
            expected_step_ids=saved_ids, before_step_id=saved_ids[1],
            revised_criterion="Check source attribution before publishing")
        revised = inserted["goal"]
        assert inserted["task_id"] is None and inserted["continued"] is False
        assert revised["state"] == "paused" and revised["current_step"] == 1
        assert [step["id"] for step in revised["steps"]] == [
            saved_ids[0], revised["steps"][1]["id"], saved_ids[1], saved_ids[2]]
        assert revised["steps"][0]["result_binding"] == paused["steps"][0]["result_binding"]
        assert (revised["request_budget"], revised["token_budget"]) == saved_budget
        assert len(store.jobs(10)) == 1
        assert any(item["kind"] == "goal_prerequisite_added" for item in revised["history"])
        assert all("attribution" not in item["detail"] for item in revised["history"])
        with pytest.raises(ValueError, match="checkpoint changed"):
            service.goal_action(goal["id"], "insert_prerequisite", expected_current_step=1,
                expected_step_ids=saved_ids, before_step_id=saved_ids[1],
                revised_criterion="Stale duplicate insertion")
    finally:
        service.close()
        store.db.close()

    reopened = Store(path)
    resumed = TaskService(Settings(mode="FREE"), store=reopened,
                          executor=lambda *_args: "Synthetic prerequisite result")
    try:
        resumed._recover_goal_execution()
        assert reopened.get_goal(goal["id"])["state"] == "paused"
        assert len(reopened.jobs(10)) == 1
        started = resumed.goal_action(goal["id"], "resume")
        assert "Check source attribution before publishing" in reopened.job(started["task_id"])["prompt"]
        assert wait_for(reopened, started["task_id"])["state"] == "completed"
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and reopened.get_goal(goal["id"])["steps"][1]["state"] != "completed":
            time.sleep(0.01)
        assert reopened.get_goal(goal["id"])["steps"][1]["state"] == "completed"
        continued = accept_current(resumed, goal["id"], "Owner checked the source attribution.",
                                   reopened.get_goal(goal["id"])["steps"][1]["criterion_ids"], step_index=1)
        assert continued["task_id"]
        assert "Publish summary" in reopened.job(continued["task_id"])["prompt"]
    finally:
        resumed.close()
        reopened.db.close()


def test_prerequisite_requires_paused_untouched_target_and_keeps_allowance(tmp_path):
    store = Store(tmp_path / "goal-prerequisite-boundaries.sqlite")
    try:
        goal = store.create_goal("Review local dependencies", ["First", "Second", "Third"])
        ids = [step["id"] for step in goal["steps"]]
        with pytest.raises(ValueError, match="pause"):
            store.insert_goal_prerequisite(goal["id"], 0, ids, ids[0], "Prepare a source")
        store.set_goal_state(goal["id"], "active")
        queued = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        store.set_goal_state(goal["id"], "paused")
        with pytest.raises(ValueError, match="untouched"):
            store.insert_goal_prerequisite(goal["id"], 0, ids, ids[0], "Prepare a source")
        with pytest.raises(ValueError, match="credential"):
            store.insert_goal_prerequisite(goal["id"], 0, ids, ids[1], "api_key=synthetic-secret")
        with pytest.raises(ValueError, match="checkpoint changed"):
            store.insert_goal_prerequisite(goal["id"], 1, ids, ids[1], "Prepare a source")
        before = store.get_goal(goal["id"])
        inserted = store.insert_goal_prerequisite(goal["id"], 0, ids, ids[1], "Prepare a source")
        assert inserted["steps"][0] == before["steps"][0]
        assert store.job(queued) is not None
        assert inserted["current_step"] == 0 and inserted["state"] == "paused"
        assert inserted["request_budget"] == before["request_budget"]
        assert inserted["token_budget"] == before["token_budget"]
        assert len(store.jobs(10)) == 1
        full = store.create_goal("Bounded plan", [f"Criterion {index}" for index in range(10)])
        store.set_goal_state(full["id"], "active")
        store.set_goal_state(full["id"], "paused")
        full_ids = [step["id"] for step in full["steps"]]
        with pytest.raises(ValueError, match="checkpoint is invalid"):
            store.insert_goal_prerequisite(full["id"], 0, full_ids, full_ids[0], "Eleventh step")
        assert len(store.get_goal(full["id"])["steps"]) == 10
    finally:
        store.db.close()


def test_goal_prerequisite_api_requires_auth_exact_checkpoint_and_no_dispatch(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "goal-prerequisite-fixture-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        goal = server.tasks.store.create_goal("Review a local plan", ["Check source", "Publish summary"])
        server.tasks.store.set_goal_state(goal["id"], "active")
        server.tasks.store.set_goal_state(goal["id"], "paused")
        ids = [step["id"] for step in goal["steps"]]
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}"
        payload = {"action": "insert_prerequisite", "expected_current_step": 0,
                   "expected_step_ids": ids, "before_step_id": ids[0],
                   "revised_criterion": "Check source attribution"}
        headers = {"Authorization": "Bearer goal-prerequisite-fixture-token", "Origin": "tauri://localhost",
                   "Content-Type": "application/json"}
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(),
                                                          method="POST"), timeout=2)
        assert denied.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as invalid:
            urllib.request.urlopen(urllib.request.Request(url, data=json.dumps({**payload, "unexpected": True}).encode(),
                                                          headers=headers, method="POST"), timeout=2)
        assert invalid.value.code == 400
        with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(),
                                                           headers=headers, method="POST"), timeout=2) as response:
            saved = json.loads(response.read())
        assert saved["task_id"] is None and saved["continued"] is False
        assert saved["goal"]["state"] == "paused" and saved["goal"]["current_step"] == 0
        assert saved["goal"]["steps"][0]["title"] == "Check source attribution"
        assert [step["id"] for step in saved["goal"]["steps"]][1:] == ids
        assert server.tasks.store.jobs(10) == []
        with pytest.raises(urllib.error.HTTPError) as stale:
            urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(),
                                                          headers=headers, method="POST"), timeout=2)
        assert stale.value.code == 400
        assert server.tasks.store.get_goal(goal["id"])["state"] == "paused"
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_goal_future_reorder_refuses_any_previously_executed_future_step(tmp_path):
    store = Store(tmp_path / "goal-future-executed.sqlite")
    try:
        goal = store.create_goal("Review the exact future order", ["First", "Second", "Third"])
        store.set_goal_state(goal["id"], "active")
        ids = [step["id"] for step in goal["steps"]]
        row = store.db.execute("SELECT steps_json FROM goals WHERE id=?", (goal["id"],)).fetchone()
        steps = json.loads(row["steps_json"])
        steps[2]["attempts"] = 1  # Legacy or inconsistent checkpoint must fail closed.
        with store.db:
            store.db.execute("UPDATE goals SET steps_json=? WHERE id=?", (json.dumps(steps), goal["id"]))
        with pytest.raises(ValueError, match="executed or reviewed"):
            store.reorder_goal_future(goal["id"], 0, ids, [ids[2], ids[1]])
        assert [step["id"] for step in store.get_goal(goal["id"])["steps"]] == ids
    finally:
        store.db.close()


def test_goal_replan_waits_for_child_and_never_retries_exhausted_milestone(tmp_path):
    store = Store(tmp_path / "goal-replan-children.sqlite")
    try:
        goal = store.create_goal("Local fixture", ["Check result"])
        store.set_goal_state(goal["id"], "active")
        with pytest.raises(ValueError, match="changed; reload before queueing"):
            store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]},
                                  prompt="Stale task instructions", expected_step_id=str(uuid.uuid4()))
        assert store.get_goal(goal["id"])["steps"][0]["job_id"] is None
        root = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(root)
        child = store.create_job("Synthetic specialist", parent_job_id=root)
        assert store.finish_running_job(root, "failed", error="synthetic failure")
        # Model a persisted pre-fix paused checkpoint whose failed root still
        # has an unsettled child; the normal Pause path now cancels that tree.
        store.db.execute("UPDATE goals SET state='paused' WHERE id=?", (goal["id"],))
        store.db.commit()
        step = store.get_goal(goal["id"])["steps"][0]
        with pytest.raises(ValueError, match="specialist tasks must settle"):
            store.replan_goal_step(goal["id"], 0, step["id"], root, "New local criterion")
        assert store.cancel_job(child)
        revised = store.replan_goal_step(goal["id"], 0, step["id"], root, "New local criterion")
        assert revised["steps"][0]["prior_job_ids"] == [root]
        assert revised["steps"][0]["attempts"] == 1
        assert revised["state"] == "paused" and revised["request_budget"]["used"] == 0
    finally:
        store.db.close()


def test_goal_replan_api_requires_exact_fields_and_returns_revised_checkpoint(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "goal-replan-fixture-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    headers = {"Authorization": "Bearer goal-replan-fixture-token", "Origin": "tauri://localhost",
               "Content-Type": "application/json"}
    try:
        goal = server.tasks.create_goal("Local API fixture", ["Inspect the local result"])
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}"
        server.tasks.store.set_goal_state(goal["id"], "active")
        task_id = server.tasks.store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert server.tasks.store.claim_job(task_id)
        assert server.tasks.store.finish_running_job(task_id, "failed", error="fixture error")
        server.tasks.store.set_goal_state(goal["id"], "paused")
        step = server.tasks.store.get_goal(goal["id"])["steps"][0]
        payload = {"action": "replan", "step_index": 0, "expected_step_id": step["id"],
                   "expected_job_id": task_id, "revised_criterion": "Inspect saved local evidence"}
        bad = urllib.request.Request(url, data=json.dumps(payload | {"unexpected": True}).encode(),
                                     headers=headers, method="POST")
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(bad, timeout=2)
        assert denied.value.code == 400
        request = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=2) as response:
            revised = json.loads(response.read())
        assert response.status == 200
        assert revised["continued"] is False and revised["task_id"] is None
        assert revised["goal"]["state"] == "paused"
        assert revised["goal"]["acceptance_criteria"][0]["text"] == "Inspect saved local evidence"
        assert revised["goal"]["steps"][0]["prior_job_ids"] == [task_id]
        assert server.tasks.store.job(task_id)["state"] == "failed"
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_goal_future_reorder_api_is_authenticated_and_never_starts_work(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "goal-order-fixture-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    headers = {"Authorization": "Bearer goal-order-fixture-token", "Origin": "tauri://localhost",
               "Content-Type": "application/json"}
    try:
        goal = server.tasks.create_goal("Order local dependencies", ["Initial check", "Draft", "Publish", "Verify facts"])
        server.tasks.store.set_goal_state(goal["id"], "active")
        ids = [step["id"] for step in goal["steps"]]
        payload = {"action": "reorder_future", "expected_current_step": 0,
                   "expected_step_ids": ids, "ordered_future_step_ids": [ids[1], ids[3], ids[2]]}
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}"
        with pytest.raises(urllib.error.HTTPError) as unauthenticated:
            urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST"), timeout=2)
        assert unauthenticated.value.code == 401
        unauthenticated.value.close()
        with pytest.raises(urllib.error.HTTPError) as unknown_field:
            urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload | {"allow_paid": True}).encode(),
                                                     headers=headers, method="POST"), timeout=2)
        assert unknown_field.value.code == 400
        unknown_field.value.close()
        with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(),
                                                           headers=headers, method="POST"), timeout=2) as response:
            result = json.load(response)
        assert result["continued"] is False and result["task_id"] is None
        assert [step["id"] for step in result["goal"]["steps"]] == [ids[0], ids[1], ids[3], ids[2]]
        assert result["goal"]["request_budget"]["used"] == 0
        assert server.tasks.store.jobs(100) == []
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_goal_rejection_api_requires_exact_fields_and_pauses_without_dispatch(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "goal-rejection-fixture-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    headers = {"Authorization": "Bearer goal-rejection-fixture-token", "Origin": "tauri://localhost",
               "Content-Type": "application/json"}
    try:
        goal = server.tasks.create_goal("Local API fixture", ["Cite the fixture", "Check the result"])
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}"
        server.tasks.store.set_goal_state(goal["id"], "active")
        task_id = server.tasks.store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert server.tasks.store.claim_job(task_id)
        assert server.tasks.store.finish_running_job(task_id, "completed", result="Synthetic result without citation")
        server.tasks.store.advance_goal_after_completed_job(task_id)
        step = server.tasks.store.get_goal(goal["id"])["steps"][0]
        payload = {"action": "reject", "step_index": 0, "expected_step_id": step["id"],
                   "expected_job_id": task_id, "rejection_reason": "Citation missing"}
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload | {"extra": True}).encode(),
                                                     headers=headers, method="POST"), timeout=2)
        assert denied.value.code == 400
        denied.value.close()
        with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(),
                                                           headers=headers, method="POST"), timeout=2) as response:
            result = json.loads(response.read())
        assert result["goal"]["state"] == "paused" and result["goal"]["steps"][0]["state"] == "rejected"
        assert result["task_id"] is None and result["continued"] is False
        assert result["goal"]["steps"][1]["job_id"] is None
        assert all("Citation missing" not in event["detail"] for event in result["goal"]["history"])
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_goal_recovery_api_requires_fresh_exact_owner_review_without_dispatch(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "goal-recovery-fixture-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    headers = {"Authorization": "Bearer goal-recovery-fixture-token", "Origin": "tauri://localhost",
               "Content-Type": "application/json"}
    try:
        goal = server.tasks.create_goal("Local API recovery", ["Inspect the local fixture"])
        store = server.tasks.store
        store.set_goal_state(goal["id"], "active")
        failed_job = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(failed_job)
        assert store.finish_running_job(failed_job, "failed", error="private synthetic failure")
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}"
        proposal_url = url + "/recovery-proposal"
        with pytest.raises(urllib.error.HTTPError) as unauthenticated:
            urllib.request.urlopen(proposal_url, timeout=2)
        assert unauthenticated.value.code == 401
        unauthenticated.value.close()
        with urllib.request.urlopen(urllib.request.Request(proposal_url, headers=headers), timeout=2) as response:
            proposal = json.load(response)["proposal"]
        assert proposal["job_id"] == failed_job
        assert proposal["failure_category"] == "execution_failed"
        assert "unclassified reason" in proposal["next_step"]
        assert "private synthetic failure" not in json.dumps(proposal)
        payload = {"action": "review_recovery", "step_index": 0, "expected_step_id": proposal["step_id"],
                   "expected_job_id": failed_job, "proposal_sha256": proposal["proposal_sha256"],
                   "owner_note": "Checked the stored task and confirmed a bounded local retry."}
        with pytest.raises(urllib.error.HTTPError) as bad_fields:
            urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload | {"allow_paid": True}).encode(),
                                                     headers=headers, method="POST"), timeout=2)
        assert bad_fields.value.code == 400
        bad_fields.value.close()
        assert store.reserve_token_budget(goal["id"], 1)
        with pytest.raises(urllib.error.HTTPError) as stale:
            urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(),
                                                     headers=headers, method="POST"), timeout=2)
        assert stale.value.code == 400
        stale.value.close()
        with urllib.request.urlopen(urllib.request.Request(proposal_url, headers=headers), timeout=2) as response:
            fresh = json.load(response)["proposal"]
        payload["proposal_sha256"] = fresh["proposal_sha256"]
        with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(),
                                                           headers=headers, method="POST"), timeout=2) as response:
            reviewed = json.load(response)
        assert reviewed["continued"] is False and reviewed["task_id"] is None
        assert reviewed["goal"]["steps"][0]["recovery_review"]["job_id"] == failed_job
        assert reviewed["goal"]["request_budget"]["used"] == fresh["request_budget"]["used"]
        assert not any("Checked the stored task" in row["detail"] for row in reviewed["goal"]["history"])
        with pytest.raises(urllib.error.HTTPError) as duplicate:
            urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(),
                                                     headers=headers, method="POST"), timeout=2)
        assert duplicate.value.code == 400
        duplicate.value.close()
        assert store.get_goal(goal["id"])["steps"][0]["job_id"] == failed_job
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_exact_result_binding_api_is_authenticated_and_field_strict(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "goal-binding-fixture-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    headers = {"Authorization": "Bearer goal-binding-fixture-token", "Origin": "tauri://localhost",
               "Content-Type": "application/json"}
    try:
        goal = server.tasks.create_goal("Local binding API fixture", ["Confirm the saved row count"])
        store = server.tasks.store
        store.set_goal_state(goal["id"], "active")
        task_id = store.queue_goal_step(goal["id"], 0, {"request_budget_id": goal["id"]})
        assert store.claim_job(task_id)
        result = "Synthetic saved result contains three checked rows."
        assert store.finish_running_job(task_id, "completed", result=result)
        step = store.advance_goal_after_completed_job(task_id)["steps"][0]
        url = f"http://127.0.0.1:{server.server_port}/v1/goals/{goal['id']}"
        payload = {"action": "accept_verified", "step_index": 0, "expected_step_id": step["id"],
                   "expected_job_id": task_id, "result_sha256": hashlib.sha256(result.encode()).hexdigest(),
                   "result_excerpt": "three checked rows", "evidence": "Owner checked the saved row count.",
                   "accepted_criteria": step["criterion_ids"]}
        legacy_payload = {"action": "accept", "step_index": 0,
                          "evidence": payload["evidence"],
                          "accepted_criteria": payload["accepted_criteria"]}
        with pytest.raises(urllib.error.HTTPError) as legacy_api:
            urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(legacy_payload).encode(),
                                                     headers=headers, method="POST"), timeout=2)
        assert legacy_api.value.code == 400
        legacy_api.value.close()
        with pytest.raises(ValueError, match="goal action must be"):
            server.tasks.goal_action(goal["id"], "accept", payload["evidence"],
                                     payload["accepted_criteria"], step_index=0)
        with pytest.raises(ValueError, match="exact result binding"):
            store.accept_goal_step(goal["id"], 0, payload["evidence"],
                                   payload["accepted_criteria"])
        assert store.get_goal(goal["id"])["steps"][0]["state"] == "completed"
        assert store.goal_evidence_bindings(goal["id"])[0]["status"] == "not_accepted"
        with pytest.raises(urllib.error.HTTPError) as bad_fields:
            urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload | {"extra": True}).encode(),
                                                     headers=headers, method="POST"), timeout=2)
        assert bad_fields.value.code == 400
        bad_fields.value.close()
        with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(),
                                                           headers=headers, method="POST"), timeout=2) as response:
            accepted = json.loads(response.read())
        assert accepted["goal"]["state"] == "completed"
        binding_url = url + "/evidence-bindings"
        with pytest.raises(urllib.error.HTTPError) as unauthenticated:
            urllib.request.urlopen(binding_url, timeout=2)
        assert unauthenticated.value.code == 401
        unauthenticated.value.close()
        with urllib.request.urlopen(urllib.request.Request(binding_url, headers=headers), timeout=2) as response:
            projection = json.loads(response.read())
        assert projection == {"goal_id": goal["id"], "bindings": [
            {"step_index": 0, "step_id": step["id"], "status": "current"}]}
        assert "three checked rows" not in json.dumps(projection)
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_goal_milestone_suggestion_is_bounded_editable_and_inert(tmp_path):
    store = Store(tmp_path / "goal-draft-suggestion.sqlite")
    service = TaskService(Settings(), store=store,
                          executor=lambda *_args: pytest.fail("goal draft must not execute a task"))
    try:
        explicit = service.suggest_goal_milestones(
            "1. Inspect the local fixture\n2. Record the finding; Verify the saved result")
        assert explicit["method"] == "explicit_clauses"
        assert explicit["acceptance_criteria"] == [
            "Inspect the local fixture", "Record the finding", "Verify the saved result"]
        repeated = service.suggest_goal_milestones(
            "Inspect   the local fixture\nInspect the local fixture; Record the finding")
        assert repeated["method"] == "explicit_clauses"
        assert repeated["acceptance_criteria"] == ["Inspect   the local fixture", "Record the finding"]
        ordered = service.suggest_goal_milestones(
            "First, inspect the local fixture. Then, record the finding. Finally, verify the saved result.")
        assert ordered["method"] == "explicit_clauses"
        assert ordered["acceptance_criteria"] == [
            "inspect the local fixture.", "record the finding.", "verify the saved result."]
        assert ordered["source_objective"].startswith("First,")
        assert service.suggest_goal_milestones(
            "Inspect the local fixture. Then, record the finding.")["method"] == "review_template"
        assert "Nothing was saved, executed or sent" in explicit["disclosure"]
        assert store.goals() == [] and store.jobs(10) == []

        template = service.suggest_goal_milestones("Produce a local evidence summary")
        assert template["method"] == "objective_outline"
        assert len(template["acceptance_criteria"]) == 3
        assert all(0 < len(item) <= 500 for item in template["acceptance_criteria"])
        assert template["source_objective"] == "Produce a local evidence summary"
        with pytest.raises(ValueError, match="at most 10"):
            service.suggest_goal_milestones("; ".join(f"Step {index}" for index in range(11)))
        with pytest.raises(ValueError, match="500 characters"):
            service.suggest_goal_milestones("First result\n" + "x" * 501)
        with pytest.raises(ValueError, match="500 characters"):
            service.suggest_goal_milestones("First, inspect. Then, " + "x" * 501)
        with pytest.raises(ValueError, match="credential"):
            service.suggest_goal_milestones("Check the local fixture; password=synthetic-secret")
        assert store.goals() == [] and store.jobs(10) == []
    finally:
        service.close()
        store.db.close()


def test_goal_milestone_suggestion_api_requires_auth_and_never_creates_a_goal(monkeypatch, tmp_path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "goal-draft-fixture-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    server.tasks._executor = lambda *_args: pytest.fail("draft suggestion must not invoke provider")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/goals/suggest-milestones"
    headers = {"Authorization": "Bearer goal-draft-fixture-token", "Origin": "tauri://localhost",
               "Content-Type": "application/json"}
    try:
        payload = json.dumps({"objective": "Inspect fixture; Record evidence"}).encode()
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url, data=payload, method="POST"), timeout=2)
        assert denied.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as malformed:
            urllib.request.urlopen(urllib.request.Request(url, data=json.dumps({
                "objective": "Inspect fixture", "start": True}).encode(), headers=headers,
                method="POST"), timeout=2)
        assert malformed.value.code == 400
        with urllib.request.urlopen(urllib.request.Request(url, data=payload, headers=headers,
                                                            method="POST"), timeout=2) as response:
            draft = json.loads(response.read())["draft"]
        assert draft["acceptance_criteria"] == ["Inspect fixture", "Record evidence"]
        assert server.tasks.store.goals() == [] and server.tasks.store.jobs(10) == []
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_unreadable_goal_does_not_hide_other_pages_or_recover_work(tmp_path):
    store = Store(tmp_path / "invalid-goal-list.sqlite")
    good = store.create_goal("Healthy objective", ["Verify local evidence"])
    bad = store.create_goal("Damaged objective", ["Inspect fixture"])
    with store.db:
        store.db.execute("UPDATE goals SET state='active', steps_json=? WHERE id=?", ("{invalid", bad["id"]))
    page = store.goal_page(limit=1)
    assert page["goals"][0]["id"] == bad["id"]
    assert page["goals"][0]["checkpoint_unavailable"] is True
    assert not page["goals"][0]["steps"]
    next_page = store.goal_page(after=page["older_cursor"], limit=1)
    assert next_page["goals"][0]["id"] == good["id"]
    assert store.pause_invalid_goal_cursor(bad["id"], 0)
    assert store.db.execute("SELECT state,steps_json FROM goals WHERE id=?", (bad["id"],)).fetchone()[:] == ("paused", "{invalid")
    assert not store.jobs(10)
