import json
import sqlite3
import threading
import time
import uuid
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from omnix.config import Settings
from omnix.desktop_server import Handler
from omnix.store import Store
from omnix.task_service import TaskService


def approve_current_improvement(store: Store, proposal_id: str) -> dict:
    reviewed = store.workforce_improvement_proposal(proposal_id)
    return store.decide_workforce_improvement_proposal(proposal_id, "approved", reviewed["evidence_sha256"])


def test_improvement_comparison_binds_exact_source_and_rejects_tampered_changes(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "comparison-fixture-token")
    store = Store(tmp_path / "proposal-comparison.sqlite3")
    service = TaskService(Settings(), store=store)
    try:
        team_id = service.save_workforce("Fixture team", [{"role": "Reviewer", "prompt": "Review the local report"}], "")
        team = next(item for item in store.workforce() if item["id"] == team_id)
        parent = store.create_job("Fixture parent")
        for index in range(3):
            child = store.create_job(f"Private fixture {index}", parent_job_id=parent,
                policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                        "workforce_name": team["name"], "workforce_revision": team["revision"]}, delegation_role="Reviewer")
            store.finish_job(child, "failed", result="Private fixture result")
        proposal_id = store.generate_workforce_improvement_proposals()[0]
        proposal = store.workforce_improvement_proposal(proposal_id)
        comparison = store.workforce_improvement_comparison(proposal_id)
        assert comparison["source_instruction"] == "Review the local report"
        assert comparison["proposed_instruction"] == proposal["proposed_instruction"]
        assert comparison["proposed_instruction"] == comparison["source_instruction"] + "\n\n" + comparison["added_instruction"]
        assert comparison["source_is_current"] and not comparison["policy_changed"]
        assert comparison["evidence_sha256"] == proposal["evidence_sha256"]
        assert "Private fixture" not in json.dumps(comparison)
        assert store.workforce_improvement_proposal(proposal_id)["state"] == "pending"
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.tasks = service
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/v1/workforce/learning/proposals/{proposal_id}/comparison"
            headers = {"Authorization": "Bearer comparison-fixture-token", "Origin": "tauri://localhost"}
            with pytest.raises(urllib.error.HTTPError) as denied:
                urllib.request.urlopen(url, timeout=5)
            assert denied.value.code == 401
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=5) as response:
                assert json.load(response)["comparison"] == comparison
            with pytest.raises(urllib.error.HTTPError) as invalid:
                urllib.request.urlopen(urllib.request.Request(url + "?extra=1", headers=headers), timeout=5)
            assert invalid.value.code == 409
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=5)
        assert comparison["outcome_review"]["baseline"]["sample_count"] == 3
        assert comparison["outcome_review"]["follow_up"] is None
        newer = store.create_job("Private newer fixture", parent_job_id=parent,
            policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                    "workforce_name": team["name"], "workforce_revision": team["revision"]}, delegation_role="Reviewer")
        store.finish_job(newer, "failed", error="Private new failure")
        stale = store.workforce_improvement_comparison(proposal_id)["outcome_review"]
        assert stale["baseline"] is None
        assert stale["baseline_expected_sha256"] == proposal["evidence"]["sampled_task_ids_sha256"]
        with store.db:
            store.db.execute("UPDATE workforce_improvement_proposals SET proposed_instruction=? WHERE id=?", ("Unrelated replacement", proposal_id))
        with pytest.raises(ValueError, match="does not match"):
            store.workforce_improvement_comparison(proposal_id)
        with store.db:
            store.db.execute("UPDATE workforce_improvement_proposals SET proposed_instruction=? WHERE id=?", (proposal["proposed_instruction"], proposal_id))
            store.db.execute("DELETE FROM workforce_versions WHERE team_id=? AND revision=?", (team_id, team["revision"]))
        with pytest.raises(ValueError, match="source Workforce revision"):
            store.workforce_improvement_comparison(proposal_id)
    finally:
        service.close()
        store.db.close()


def test_rating_correction_preserves_history_and_invalidates_exact_proposal(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "rating-correction-fixture-token")
    store = Store(tmp_path / "rating-correction.sqlite3")
    try:
        team_id = store.save_workforce("Local team", [{"role": "Reviewer", "prompt": "Review local evidence"}], "")
        team = next(item for item in store.workforce() if item["id"] == team_id)
        parent = store.create_job("Synthetic parent")
        reviews = []
        for rating in (1, 2, 2):
            child = store.create_job("Private synthetic task", parent_job_id=parent,
                policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                        "workforce_name": team["name"], "workforce_revision": team["revision"]}, delegation_role="Reviewer")
            assert store.finish_job(child, "completed", result="Private synthetic result")
            reviews.append(store.evaluate_task_learning(child, rating, "Private feedback", "Manual proposal"))
        store.generate_workforce_improvement_proposals()
        proposal = store.workforce_learning_overview()["improvement_proposals"][0]
        approved = approve_current_improvement(store, proposal["id"])
        review = store.decide_task_learning(reviews[0]["id"], "approved")
        service = TaskService(Settings(), store=store)
        class FixtureHandler(Handler):
            def _store(self):
                return store
        server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
        server.tasks = service
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/v1/learning/{review['id']}"
            payload = json.dumps({"rating": 2, "expected_updated": review["updated"], "reason": "entry_error"}).encode()
            headers = {"Authorization": "Bearer rating-correction-fixture-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
            with pytest.raises(urllib.error.HTTPError) as denied:
                urllib.request.urlopen(urllib.request.Request(url, data=payload, method="POST"), timeout=5)
            assert denied.value.code == 401
            try:
                with urllib.request.urlopen(urllib.request.Request(url, data=payload, headers=headers, method="POST"), timeout=5) as response:
                    corrected = json.load(response)["review"]
            except urllib.error.HTTPError as exc:
                pytest.fail(f"Correction endpoint returned {exc.code}: {exc.read().decode()}")
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=5); service.close()
        assert corrected["state"] == "pending" and corrected["feedback"] == "Private feedback"
        assert corrected["rating_corrections"]["entries"][0]["manual_approval_revoked"] is True
        with pytest.raises(ValueError, match="changed"):
            store.correct_task_learning_rating(review["id"], 3, review["updated"], "entry_error")
        restored = store.correct_task_learning_rating(review["id"], 1, corrected["updated"], "new_evidence")
        assert len(restored["rating_corrections"]["entries"]) == 2
        current = store.workforce_improvement_proposal(approved["id"])
        assert store._current_improvement_evidence(current) != current["evidence"]
        refreshed = store.decide_workforce_improvement_proposal(approved["id"], "refresh", approved["evidence_sha256"])
        assert refreshed["state"] == "pending"
        assert refreshed["evidence"]["rating_corrections_sha256"]
        assert store.workforce_improvement_history(approved["id"])["events"][-1]["approval_revoked"] is True
        assert "Private feedback" not in json.dumps(restored["rating_corrections"])
    finally:
        store.db.close()


def test_workforce_versions_migrate_with_backup_and_backfill(tmp_path: Path):
    path = tmp_path / "history.sqlite3"
    store = Store(path)
    team = store.save_workforce("Synthetic team", [{"role": "Reader", "prompt": "Original instruction"}], "initial context")
    store.db.execute("DROP TABLE workforce_versions")
    store.db.commit()
    store.db.close()

    migrated = Store(path)
    history = migrated.workforce_history(team)
    assert len(history["versions"]) == 1
    assert history["versions"][0]["current"] is True
    assert history["versions"][0]["tasks"][0]["prompt"] == "Original instruction"
    backups = list(tmp_path.glob("history.sqlite3.pre-request-budget-*.bak"))
    assert len(backups) == 1
    backup = sqlite3.connect(backups[0])
    try:
        assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not backup.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='workforce_versions'").fetchone()
        assert backup.execute("SELECT name FROM workforce WHERE id=?", (team,)).fetchone()[0] == "Synthetic team"
    finally:
        backup.close()
        migrated.db.close()


def test_existing_workforce_history_adds_proposal_reference_with_backup(tmp_path: Path):
    path = tmp_path / "proposal-column.sqlite3"
    store = Store(path)
    team = store.save_workforce("Synthetic team", [{"role": "Reader", "prompt": "Original instruction"}], "initial context")
    store.db.execute("ALTER TABLE workforce_versions DROP COLUMN learning_proposal_id")
    store.db.commit()
    store.db.close()

    migrated = Store(path)
    columns = {row["name"] for row in migrated.db.execute("PRAGMA table_info(workforce_versions)")}
    assert "learning_proposal_id" in columns
    assert migrated.workforce_history(team)["versions"][0]["learning_proposal_id"] is None
    backups = list(tmp_path.glob("proposal-column.sqlite3.pre-request-budget-*.bak"))
    assert len(backups) == 1
    backup = sqlite3.connect(backups[0])
    try:
        assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        backup_columns = {row[1] for row in backup.execute("PRAGMA table_info(workforce_versions)")}
        assert "learning_proposal_id" not in backup_columns
    finally:
        backup.close()
        migrated.db.close()


def test_workforce_history_is_capped_and_removed_with_team(tmp_path: Path):
    store = Store(tmp_path / "bounded-history.sqlite3")
    ident = store.save_workforce("Synthetic team", [{"role": "Reader", "prompt": "Version 0"}], "context 0")
    current = next(team for team in store.workforce() if team["id"] == ident)
    for index in range(1, 55):
        store.update_workforce(ident, "Synthetic team", [{"role": "Reader", "prompt": f"Version {index}"}], f"context {index}", current["revision"])
        current = next(team for team in store.workforce() if team["id"] == ident)
    history = store.workforce_history(ident)
    assert len(history["versions"]) == history["limit"] == 50
    assert history["versions"][0]["current"] and history["current_revision"] == current["revision"]
    assert {item["tasks"][0]["prompt"] for item in history["versions"]} == {f"Version {index}" for index in range(5, 55)}
    assert store.delete_workforce(ident)
    assert store.db.execute("SELECT COUNT(*) FROM workforce_versions WHERE team_id=?", (ident,)).fetchone()[0] == 0
    store.db.close()


def test_workforce_history_rejects_modified_snapshot(tmp_path: Path):
    store = Store(tmp_path / "integrity.sqlite3")
    ident = store.save_workforce("Synthetic team", [{"role": "Reader", "prompt": "Original instruction"}], "initial context")
    store.db.execute("UPDATE workforce_versions SET definition_json=? WHERE team_id=?", (json.dumps({"tasks": [{"role": "Reader", "prompt": "Tampered instruction"}], "shared_context": "initial context"}), ident))
    store.db.commit()
    with pytest.raises(ValueError, match="integrity check failed"):
        store.workforce_history(ident)
    store.db.close()


def test_authenticated_workforce_history_compare_and_restore_is_cas_protected(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-workforce-history-token")
    monkeypatch.setattr("omnix.desktop_server.Store", lambda *_args, **_kwargs: pytest.fail("history route must reuse TaskService-owned store"))
    store = Store(tmp_path / "history-api.sqlite3")
    service = TaskService(Settings(), store=store)
    team_id = service.save_workforce("Original team", [{"role": "Researcher", "prompt": "Original instruction", "allowed_tools": ["read_file"]}], "Original context")
    original = next(team for team in store.workforce() if team["id"] == team_id)
    service.update_workforce(team_id, "Edited team", [{"role": "Researcher", "prompt": "Edited instruction", "allowed_tools": ["read_file"]}], "Edited context", original["revision"])
    edited = next(team for team in store.workforce() if team["id"] == team_id)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = service
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/workforce/{team_id}/history"
    headers = {"Authorization": "Bearer synthetic-workforce-history-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url), timeout=3)
        assert denied.value.code == 401
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=3) as response:
            history = json.load(response)
        assert history["team_id"] == team_id and len(history["versions"]) == 2
        previous = next(version for version in history["versions"] if not version["current"])
        assert previous["tasks"][0]["prompt"] == "Original instruction"
        assert previous["shared_context"] == "Original context"
        assert "Original instruction" not in json.dumps({key: value for key, value in history.items() if key != "versions"})

        body = {"action": "restore", "version_revision": previous["revision"], "expected_revision": edited["revision"]}
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/v1/workforce/{team_id}", data=json.dumps(body).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=3) as response:
            restored = json.load(response)
        assert restored["restored"] is True
        team = restored["workforce"]
        assert team["id"] == team_id and team["name"] == "Original team"
        assert team["tasks"][0]["prompt"] == "Original instruction" and team["shared_context"] == "Original context"
        assert team["revision"] != edited["revision"]
        assert len(store.workforce_history(team_id)["versions"]) == 3

        stale = {"action": "restore", "version_revision": edited["revision"], "expected_revision": edited["revision"]}
        stale_request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/v1/workforce/{team_id}", data=json.dumps(stale).encode(), headers=headers, method="POST")
        with pytest.raises(urllib.error.HTTPError) as conflict:
            urllib.request.urlopen(stale_request, timeout=3)
        assert conflict.value.code == 400
        assert next(item for item in store.workforce() if item["id"] == team_id)["revision"] == team["revision"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        service.close()
        store.db.close()


def test_improvement_inbox_reaches_older_approved_proposal_after_crowding(tmp_path: Path):
    store = Store(tmp_path / "improvement-inbox.sqlite3")
    try:
        team_id = store.save_workforce("Measured local team", [{"role": "Reviewer", "prompt": "Original instruction"}], "")
        team = next(item for item in store.workforce() if item["id"] == team_id)
        parent = store.create_job("synthetic parent")
        for state in ("failed", "failed", "completed"):
            child = store.create_job("private exact task", parent_job_id=parent,
                policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                        "workforce_name": team["name"], "workforce_revision": team["revision"]},
                delegation_role="Reviewer")
            assert store.finish_job(child, state, result="private result" if state == "completed" else None,
                                    error="private failure" if state == "failed" else None)
        proposal_id = store.generate_workforce_improvement_proposals()[0]
        approved = approve_current_improvement(store, proposal_id)
        with store.db:
            for index in range(125):
                store.db.execute("""INSERT INTO workforce_improvement_proposals
                    (id,workforce_id,agent_id,source_revision,agent_role,signal,proposed_instruction,
                     evidence_json,state,created,updated)
                    VALUES (?,?,?,?,?,'retry_pressure','Review only',?,'pending',?,?)""",
                    (str(uuid.uuid4()), team_id, str(uuid.uuid4()), team["revision"], "Reviewer",
                     json.dumps(approved["evidence"]), approved["created"] + index + 1,
                     approved["created"] + index + 1))
        assert proposal_id not in {item["id"] for item in store.workforce_learning_overview()["improvement_proposals"]}
        seen, cursor = [], None
        while True:
            page = store.workforce_improvement_inbox_page(cursor)
            assert len(page["proposals"]) <= page["page_limit"] == 20
            seen.extend(page["proposals"])
            if page["older_cursor"] is None:
                break
            assert page["older_cursor"] == page["proposals"][-1]["id"]
            cursor = page["older_cursor"]
        assert len(seen) == len({item["id"] for item in seen}) == 126
        older = next(item for item in seen if item["id"] == proposal_id)
        assert older["state"] == "approved" and older["evidence_current"] is True
        assert older["evidence_sha256"] == approved["evidence_sha256"]
        assert "private" not in json.dumps(seen)
        with pytest.raises(ValueError, match="cursor"):
            store.workforce_improvement_inbox_page(str(uuid.uuid4()))
        with pytest.raises(ValueError, match="limit"):
            store.workforce_improvement_inbox_page(limit=100)
        withdrawn = store.decide_workforce_improvement_proposal(proposal_id, "withdraw", older["evidence_sha256"])
        assert withdrawn["state"] == "rejected"
        assert proposal_id not in {item["id"] for item in store.workforce_improvement_inbox_page(cursor)["proposals"]}
        assert next(item for item in store.workforce() if item["id"] == team_id)["revision"] == team["revision"]
    finally:
        store.db.close()


def test_improvement_inbox_api_requires_auth_and_exact_cursor(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "improvement-inbox-fixture-token")
    store = Store(tmp_path / "improvement-inbox-api.sqlite3")
    service = TaskService(Settings(), store=store)
    team_id = store.save_workforce("Local team", [{"role": "Reviewer", "prompt": "Original instruction"}], "")
    team = next(item for item in store.workforce() if item["id"] == team_id)
    with store.db:
        for index in range(21):
            store.db.execute("""INSERT INTO workforce_improvement_proposals
                (id,workforce_id,agent_id,source_revision,agent_role,signal,proposed_instruction,
                 evidence_json,state,created,updated)
                VALUES (?,?,?,?,?,'retry_pressure','Review only','{}','pending',?,?)""",
                (str(uuid.uuid4()), team_id, str(uuid.uuid4()), team["revision"], "Reviewer", float(index), float(index)))
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = service
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/workforce/learning/proposals/inbox"
    headers = {"Authorization": "Bearer improvement-inbox-fixture-token", "Origin": "tauri://localhost"}
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(url, timeout=3)
        assert denied.value.code == 401
        denied.value.close()
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=3) as response:
            first = json.load(response)
        assert len(first["proposals"]) == 20 and first["older_cursor"]
        with urllib.request.urlopen(urllib.request.Request(f"{url}?before={first['older_cursor']}", headers=headers), timeout=3) as response:
            second = json.load(response)
        assert len(second["proposals"]) == 1 and second["older_cursor"] is None
        for bad in ("invalid", "0", str(uuid.uuid4())):
            with pytest.raises(urllib.error.HTTPError) as invalid:
                urllib.request.urlopen(urllib.request.Request(f"{url}?before={bad}", headers=headers), timeout=3)
            assert invalid.value.code == 409
            invalid.value.close()
        assert store.jobs(10) == []
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        service.close()
        store.db.close()


def test_proposal_application_is_bound_to_source_team_revision_and_agent(tmp_path: Path):
    store = Store(tmp_path / "proposal-history.sqlite3")
    service = TaskService(Settings(), store=store)
    team_id = service.save_workforce("Synthetic team", [
        {"role": "Reader", "prompt": "Original instruction", "allowed_tools": ["read_file"]},
        {"role": "Reader", "prompt": "Second reader instruction", "allowed_tools": []},
    ], "synthetic context")
    current = next(team for team in store.workforce() if team["id"] == team_id)
    source_agent = current["tasks"][0]
    parent = store.create_job("synthetic parent")
    child = store.create_job("synthetic child prompt", parent_job_id=parent,
        policy={"agent_id": source_agent["agent_id"], "workforce_id": team_id,
                "workforce_name": current["name"], "workforce_revision": current["revision"]},
        delegation_role="Reader")
    assert store.finish_job(child, "completed", result="synthetic result")
    review = store.evaluate_task_learning(child, 5, "synthetic feedback", "Use a concise answer and state uncertainty.")
    assert review["evidence"]["workforce"] == {"agent_id": source_agent["agent_id"], "workforce_id": team_id,
        "workforce_name": current["name"], "workforce_revision": current["revision"]}
    proposed = [dict(item, prompt=review["instruction_proposal"]) if index == 0 else dict(item)
                for index, item in enumerate(current["tasks"])]
    with pytest.raises(ValueError, match="approved"):
        service.update_workforce(team_id, current["name"], proposed, current["shared_context"], current["revision"], review["id"])
    store.decide_task_learning(review["id"], "approved")

    other_team_id = service.save_workforce("Other team", [{"role": "Reader", "prompt": "Other instruction"}], "")
    other_team = next(team for team in store.workforce() if team["id"] == other_team_id)
    wrong_team = [dict(other_team["tasks"][0], prompt=review["instruction_proposal"])]
    with pytest.raises(ValueError, match="different or stale"):
        service.update_workforce(other_team_id, other_team["name"], wrong_team, other_team["shared_context"], other_team["revision"], review["id"])
    with pytest.raises(ValueError, match="different or stale"):
        store.update_workforce(other_team_id, other_team["name"], wrong_team, other_team["shared_context"], other_team["revision"], review["id"])

    wrong_agent = [dict(item) for item in current["tasks"]]
    wrong_agent[1]["prompt"] = review["instruction_proposal"]
    with pytest.raises(ValueError, match="exact saved agent"):
        service.update_workforce(team_id, current["name"], wrong_agent, current["shared_context"], current["revision"], review["id"])
    with pytest.raises(ValueError, match="exact saved agent"):
        service.update_workforce(team_id, current["name"], current["tasks"], current["shared_context"], current["revision"], review["id"])

    service.update_workforce(team_id, current["name"], proposed, current["shared_context"], current["revision"], review["id"])
    history = store.workforce_history(team_id)
    applied = next(item for item in history["versions"] if item["current"])
    assert applied["learning_proposal_id"] == review["id"]
    assert applied["tasks"][0]["prompt"] == review["instruction_proposal"]
    assert applied["tasks"][0]["agent_id"] == source_agent["agent_id"]
    assert applied["tasks"][0]["allowed_tools"] == ["read_file"]
    assert history["versions"][1]["learning_proposal_id"] is None
    with pytest.raises(ValueError, match="different or stale"):
        service.update_workforce(team_id, applied["name"], applied["tasks"], applied["shared_context"], applied["revision"], review["id"])
    service.close()
    store.db.close()


def test_workforce_learning_surfaces_bounded_repeated_failure_review_from_real_revision_outcomes(tmp_path: Path):
    import json

    store = Store(tmp_path / "outcome-patterns.sqlite3")
    service = TaskService(Settings(), store=store)
    team_id = service.save_workforce("Observed team", [{"role": "Reader", "prompt": "Synthetic source instruction"}], "")
    team = next(item for item in store.workforce() if item["id"] == team_id)
    member = team["tasks"][0]
    parent = store.create_job("synthetic parent")

    def record(state: str, label: str) -> str:
        child = store.create_job(f"synthetic task {label}", parent_job_id=parent,
            policy={"agent_id": member["agent_id"], "workforce_id": team_id,
                    "workforce_name": team["name"], "workforce_revision": team["revision"]},
            delegation_role=member["role"])
        assert store.claim_job(child)
        assert store.finish_job(child, state, result=f"synthetic result {label}")
        return child

    reviewed_failure = record("failed", "reviewed")
    available_failure = record("failed", "available")
    record("completed", "success")
    store.record_usage(available_failure, "synthetic-provider", "synthetic-model", 123, 45)
    store.record_usage(available_failure, "synthetic-provider", "synthetic-model", 10, 5)
    store.evaluate_task_learning(reviewed_failure, 2, "synthetic owner feedback", "")

    small_team_id = service.save_workforce("Small sample team", [{"role": "Reader", "prompt": "Other instruction"}], "")
    small_team = next(item for item in store.workforce() if item["id"] == small_team_id)
    for label in ("one", "two"):
        child = store.create_job(f"synthetic small sample {label}", parent_job_id=parent,
            policy={"agent_id": small_team["tasks"][0]["agent_id"], "workforce_id": small_team_id,
                    "workforce_name": small_team["name"], "workforce_revision": small_team["revision"]},
            delegation_role="Reader")
        assert store.finish_job(child, "failed", result="private synthetic failure")
    cancelled = store.create_job("synthetic cancelled", parent_job_id=parent,
        policy={"agent_id": member["agent_id"], "workforce_id": team_id,
                "workforce_name": team["name"], "workforce_revision": team["revision"]},
        delegation_role="Reader")
    assert store.finish_job(cancelled, "cancelled", error="cancelled")

    overview = store.workforce_learning_overview()
    candidate = next(item for item in overview["improvement_opportunities"] if item["team_id"] == team_id)
    assert candidate["signal"] == "repeated_failures"
    assert candidate["settled_tasks"] == 3 and candidate["failed_tasks"] == 2
    assert available_failure in candidate["reviewable_task_ids"]
    assert reviewed_failure not in candidate["reviewable_task_ids"]
    assert all("prompt" not in item and "result" not in item and "feedback" not in item for item in overview["improvement_opportunities"])
    assert all(isinstance(item["recurring_across_revisions"], bool) and item["observed_revision_count"] >= 1
               for item in overview["improvement_opportunities"])
    exact_revision = next(item for item in overview["agents"] if item["team_id"] == team_id and item["workforce_revision"] == team["revision"])
    assert exact_revision["duration_samples"] == 3 and exact_revision["average_duration_seconds"] is not None
    assert exact_revision["average_attempts"] == 0.75
    assert exact_revision["provider_reported_tokens"] == 183 and exact_revision["provider_reported_token_samples"] == 1
    assert exact_revision["average_provider_reported_tokens"] == 183
    assert "synthetic task" not in json.dumps(overview["improvement_opportunities"])
    assert not any(item["team_id"] == small_team_id for item in overview["improvement_opportunities"])
    service.close()
    store.db.close()


def test_unbound_learning_proposal_cannot_be_applied_to_workforce(tmp_path: Path):
    store = Store(tmp_path / "unbound-proposal.sqlite3")
    service = TaskService(Settings(), store=store)
    team_id = service.save_workforce("Synthetic team", [{"role": "Reader", "prompt": "Original instruction"}], "")
    team = next(item for item in store.workforce() if item["id"] == team_id)
    parent = store.create_job("synthetic parent")
    child = store.create_job("legacy child", parent_job_id=parent, delegation_role="Reader")
    store.finish_job(child, "completed", result="synthetic result")
    review = store.evaluate_task_learning(child, 4, "feedback", "unbound proposal")
    store.decide_task_learning(review["id"], "approved")
    tasks = [dict(team["tasks"][0], prompt=review["instruction_proposal"])]
    with pytest.raises(ValueError, match="no saved Workforce source binding"):
        service.update_workforce(team_id, team["name"], tasks, team["shared_context"], team["revision"], review["id"])
    service.close()
    store.db.close()


def test_generated_workforce_improvement_requires_review_exact_revision_and_can_be_rolled_back(tmp_path: Path):
    store = Store(tmp_path / "governed-improvements.sqlite3")
    service = TaskService(Settings(provider="omniroute", free_models=["free-model"]), store=store)
    team_id = service.save_workforce("Measured team", [{"role": "Reviewer", "prompt": "Original", "model": "free-model", "allowed_tools": ["read_file"]}], "Shared context")
    team = next(item for item in store.workforce() if item["id"] == team_id)
    parent = store.create_job("synthetic parent")
    child_ids = []
    for index, state in enumerate(("failed", "failed", "completed")):
        child = store.create_job(f"private prompt {index}", parent_job_id=parent,
            policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                    "workforce_name": team["name"], "workforce_revision": team["revision"]},
            delegation_role="Reviewer")
        store.db.execute("UPDATE jobs SET attempts=1 WHERE id=?", (child,))
        assert store.finish_job(child, state, result=f"private result {index}")
        child_ids.append(child)
    store.record_usage(child_ids[0], "synthetic-provider", "synthetic-model", 10, 10)
    store.record_usage(child_ids[1], "synthetic-provider", "synthetic-model", 10, 10)
    store.record_usage(child_ids[-1], "synthetic-provider", "synthetic-model", 30, 20)

    created = store.generate_workforce_improvement_proposals()
    assert len(created) == 1
    proposal = store.workforce_improvement_proposal(created[0])
    assert proposal and proposal["state"] == "pending"
    assert proposal["source_revision"] == team["revision"]
    assert proposal["evidence"]["settled_tasks"] == 3
    assert proposal["evidence"]["failed_tasks"] == 2
    assert proposal["evidence"]["average_settled_attempts"] == 1
    assert proposal["evidence"]["average_provider_reported_tokens"] == 30
    assert proposal["evidence"]["provider_reported_token_samples"] == 3
    assert proposal["proposed_instruction"].startswith("Original\n\nAdditional procedure check:\n")
    assert "private prompt" not in json.dumps(proposal)
    assert "private result" not in json.dumps(proposal)
    assert store.generate_workforce_improvement_proposals() == []

    approve_current_improvement(store, proposal["id"])
    with pytest.raises(ValueError, match="Team changed since it was loaded"):
        store.update_workforce(team_id, team["name"], team["tasks"], team["shared_context"], "0" * 64, proposal["id"])
    current = next(item for item in store.workforce() if item["id"] == team_id)
    revised_tasks = [dict(current["tasks"][0], prompt=proposal["proposed_instruction"])]
    with store.db:
        store.db.execute("UPDATE workforce_improvement_proposals SET proposed_instruction=? WHERE id=?",
                         ("Generic replacement", proposal["id"]))
    with pytest.raises(ValueError, match="replace or exceed the saved assignment"):
        service.update_workforce(team_id, current["name"],
                                 [dict(current["tasks"][0], prompt="Generic replacement")], current["shared_context"],
                                 current["revision"], proposal["id"])
    with store.db:
        store.db.execute("UPDATE workforce_improvement_proposals SET proposed_instruction=? WHERE id=?",
                         (proposal["proposed_instruction"], proposal["id"]))
    service.update_workforce(team_id, current["name"], revised_tasks, current["shared_context"], current["revision"], proposal["id"])
    applied = next(item for item in store.workforce() if item["id"] == team_id)
    applied_proposal = store.workforce_improvement_proposal(proposal["id"])
    assert applied_proposal["state"] == "applied"
    assert applied_proposal["applied_revision"] == applied["revision"]
    assert applied["tasks"][0]["model"] == "free-model"
    assert applied["tasks"][0]["allowed_tools"] == ["read_file"]
    assert applied["tasks"][0]["prompt"] == proposal["proposed_instruction"]
    assert applied["tasks"][0]["prompt"].startswith("Original\n\n")
    history = store.workforce_history(team_id)
    assert next(item for item in history["versions"] if item["current"])["learning_proposal_id"] == proposal["id"]

    later_parent = store.create_job("synthetic later parent")
    for index in range(3):
        child = store.create_job(f"later synthetic failure {index}", parent_job_id=later_parent,
            policy={"agent_id": applied["tasks"][0]["agent_id"], "workforce_id": team_id,
                    "workforce_name": applied["name"], "workforce_revision": applied["revision"]},
            delegation_role="Reviewer")
        assert store.finish_job(child, "failed", error="synthetic")
        store.record_usage(child, "synthetic-provider", "synthetic-model", 12, 8)
    monitored = next(item for item in store.workforce_learning_overview()["improvement_proposals"] if item["id"] == proposal["id"])
    assert monitored["follow_up"]["settled_tasks"] == 3
    assert monitored["deterioration_signal"] is True
    assert monitored["comparison"]["status"] == "observational"
    assert monitored["comparison"]["failed_rate_delta"] == pytest.approx(0.3333, abs=0.0001)
    assert monitored["comparison"]["average_tokens_per_task_delta"] == -10
    assert monitored["comparison"]["baseline_token_tasks"] == monitored["comparison"]["follow_up_token_tasks"] == 3
    review = store.workforce_improvement_comparison(proposal["id"])["outcome_review"]
    assert review["baseline"]["sample_sha256"] == proposal["evidence"]["sampled_task_ids_sha256"]
    assert review["baseline"]["sample_count"] == review["follow_up"]["sample_count"] == 3
    assert all(entry["state"] == "failed" and entry["provider_reported_tokens"] == 20
               for entry in review["follow_up"]["entries"])
    assert "later synthetic failure" not in json.dumps(review)
    assert review["applied_revision"] == applied["revision"]

    # A busy review inbox must not hide the still-applied revision's live
    # monitoring signal or the owner's rollback entry point.
    with store.db:
        for index in range(110):
            store.db.execute("""INSERT INTO workforce_improvement_proposals
                (id,workforce_id,agent_id,source_revision,agent_role,signal,proposed_instruction,
                 evidence_json,state,created,updated)
                VALUES (?,?,?,?,?,'retry_pressure','Review only','{}','pending',?,?)""",
                (str(uuid.uuid4()), team_id, str(uuid.uuid4()), team["revision"], "Reviewer",
                 time.time() + index + 1, time.time() + index + 1))
    crowded = store.workforce_learning_overview()
    assert len(crowded["improvement_proposals"]) == 100
    still_monitored = next(item for item in crowded["improvement_proposals"] if item["id"] == proposal["id"])
    assert still_monitored["active_on_current_revision"] is True
    assert still_monitored["deterioration_signal"] is True
    assert still_monitored["comparison"]["follow_up_settled_tasks"] == 3

    # The owner can restore a saved version after reviewing later outcomes.
    original = next(item for item in history["versions"] if item["revision"] == team["revision"])
    service.restore_workforce(team_id, original["revision"], applied["revision"])
    assert store.workforce_improvement_proposal(proposal["id"])["state"] == "rolled_back"
    assert [item["kind"] for item in store.workforce_improvement_history(proposal["id"])["events"]] == [
        "generated", "approved", "applied", "rolled_back"]
    service.close()
    store.db.close()


def test_improvement_approval_and_application_bind_exact_bounded_outcome_cohort(tmp_path: Path):
    store = Store(tmp_path / "bounded-proposal-cohort.sqlite3")
    service = TaskService(Settings(), store=store)
    try:
        team_id = service.save_workforce("Local review", [{"role": "Reviewer", "prompt": "Review local fixture"}], "")
        team = next(item for item in store.workforce() if item["id"] == team_id)
        parent = store.create_job("synthetic parent")
        policy = {"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                  "workforce_revision": team["revision"]}

        def settle(state: str) -> None:
            child = store.create_job("private synthetic fixture", parent_job_id=parent,
                policy=policy, delegation_role="Reviewer")
            assert store.finish_job(child, state, result="private result" if state == "completed" else None,
                                    error="synthetic failure" if state == "failed" else None)

        # At the 500-row cap a new success replaces an older success. Counts,
        # rates, ratings and timing remain identical; exact cohort identity
        # still has to invalidate the owner's saved review.
        for index in range(500):
            settle("failed" if index in {1, 2} else "completed")
        created = store.generate_workforce_improvement_proposals()
        assert len(created) == 1
        proposal_id = created[0]
        saved = store.workforce_improvement_proposal(proposal_id)
        first = saved["evidence"]
        assert first["settled_tasks"] == 500 and first["failed_tasks"] == 2
        assert len(first["sampled_task_ids_sha256"]) == 64
        assert "private synthetic fixture" not in json.dumps(saved)

        settle("completed")
        current = store._current_improvement_evidence(saved)
        assert current is not None
        assert {key: value for key, value in current.items() if key != "sampled_task_ids_sha256"} == {
            key: value for key, value in first.items() if key != "sampled_task_ids_sha256"}
        assert current["sampled_task_ids_sha256"] != first["sampled_task_ids_sha256"]
        with pytest.raises(ValueError, match="evidence changed"):
            store.decide_workforce_improvement_proposal(proposal_id, "approved", saved["evidence_sha256"])
        refreshed = store.decide_workforce_improvement_proposal(proposal_id, "refresh", saved["evidence_sha256"])
        approved = store.decide_workforce_improvement_proposal(proposal_id, "approved", refreshed["evidence_sha256"])
        tasks = [dict(team["tasks"][0], prompt=approved["proposed_instruction"])]

        settle("failed")
        with pytest.raises(ValueError, match="evidence changed"):
            service.update_workforce(team_id, team["name"], tasks, team["shared_context"],
                                     team["revision"], proposal_id)
        assert next(item for item in store.workforce() if item["id"] == team_id)["revision"] == team["revision"]
        assert store.workforce_improvement_proposal(proposal_id)["state"] == "approved"
        latest = store.decide_workforce_improvement_proposal(proposal_id, "refresh", approved["evidence_sha256"])
        assert latest["state"] == "pending"
        assert latest["evidence"]["sampled_task_ids_sha256"] != approved["evidence"]["sampled_task_ids_sha256"]
        assert "private result" not in json.dumps(latest)
        legacy = {key: value for key, value in first.items() if key != "sampled_task_ids_sha256"}
        with store.db:
            store.db.execute("UPDATE events SET detail=? WHERE task_id=? AND kind='workforce_improvement_generated'",
                (json.dumps({"evidence": legacy, "evidence_sha256": store._improvement_evidence_sha256(legacy)}),
                 proposal_id))
        historical = store.workforce_improvement_history(proposal_id)
        assert historical["events"][0]["evidence"] == legacy
        assert store.workforce_improvement_proposal(proposal_id)["evidence"] == latest["evidence"]
    finally:
        service.close()
        store.db.close()


def test_saved_improvement_review_keeps_settled_evidence_after_queued_tail(tmp_path: Path):
    store = Store(tmp_path / "queued-tail.sqlite3")
    service = TaskService(Settings(), store=store)
    try:
        team_id = service.save_workforce("Historical reviewers", [{"role": "Reviewer", "prompt": "Review local evidence"}], "")
        team = next(item for item in store.workforce() if item["id"] == team_id)
        parent = store.create_job("synthetic parent")
        policy = {"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                  "workforce_revision": team["revision"]}
        for state in ("failed", "failed", "completed"):
            child = store.create_job("private settled work", parent_job_id=parent,
                                     policy=policy, delegation_role="Reviewer")
            assert store.finish_job(child, state, error="synthetic" if state == "failed" else None)
        proposal_id = store.generate_workforce_improvement_proposals()[0]
        baseline = store.workforce_improvement_proposal(proposal_id)

        # These jobs have no outcome and cannot erase the reviewed historical
        # signal merely by occupying the bounded newest-job window.
        for _ in range(501):
            store.create_job("private queued work", parent_job_id=parent,
                             policy=policy, delegation_role="Reviewer")
        reviewed = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                        if item["id"] == proposal_id)
        assert reviewed["evidence_current"] is True
        assert reviewed["evidence_sha256"] == baseline["evidence_sha256"]
        approved = store.decide_workforce_improvement_proposal(
            proposal_id, "approved", baseline["evidence_sha256"])
        assert approved["state"] == "approved"
    finally:
        service.close()
        store.db.close()


def test_improvement_discovery_uses_settled_outcomes_after_queued_tail(tmp_path: Path):
    store = Store(tmp_path / "discovery-tail.sqlite3")
    service = TaskService(Settings(), store=store)
    try:
        team_id = service.save_workforce("Historical reviewers", [{"role": "Reviewer", "prompt": "Review local evidence"}], "")
        team = next(item for item in store.workforce() if item["id"] == team_id)
        parent = store.create_job("synthetic parent")
        policy = {"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                  "workforce_revision": team["revision"]}
        for state in ("failed", "failed", "completed"):
            child = store.create_job("private settled work", parent_job_id=parent,
                                     policy=policy, delegation_role="Reviewer")
            assert store.finish_job(child, state, error="synthetic" if state == "failed" else None)
        for _ in range(501):
            store.create_job("private queued work", parent_job_id=parent,
                             policy=policy, delegation_role="Reviewer")
        overview = store.workforce_learning_overview()
        assert overview["sampled_tasks"] == 500
        assert overview["improvement_sampled_settled_tasks"] == 3
        opportunities = overview["improvement_opportunities"]
        assert [(item["signal"], item["settled_tasks"], item["failed_tasks"]) for item in opportunities] == [
            ("repeated_failures", 3, 2)]
        assert "private settled work" not in json.dumps(opportunities)
        created = store.generate_workforce_improvement_proposals()
        assert len(created) == 1
        assert store.workforce_improvement_proposal(created[0])["evidence"]["failed_tasks"] == 2
        assert store.generate_workforce_improvement_proposals() == []
    finally:
        service.close()
        store.db.close()


def test_improvement_never_truncates_a_near_limit_saved_assignment(tmp_path: Path):
    store = Store(tmp_path / "bounded-improvement.sqlite3")
    service = TaskService(Settings(), store=store)
    try:
        team_id = service.save_workforce("Long local assignment", [{"role": "Reviewer",
            "prompt": "Review " + "x" * 9850, "model": None, "allowed_tools": []}], "")
        team = next(item for item in store.workforce() if item["id"] == team_id)
        parent = store.create_job("synthetic parent")
        for _ in range(3):
            child = store.create_job("private synthetic task", parent_job_id=parent,
                policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                        "workforce_revision": team["revision"]}, delegation_role="Reviewer")
            assert store.finish_job(child, "failed", error="private synthetic failure")
        assert any(item["signal"] == "repeated_failures" for item in
                   store.workforce_learning_overview()["improvement_opportunities"])
        assert store.generate_workforce_improvement_proposals() == []
        assert next(item for item in store.workforce() if item["id"] == team_id)["tasks"][0]["prompt"] == team["tasks"][0]["prompt"]
    finally:
        service.close()
        store.db.close()


def test_adaptive_dashboard_discloses_when_active_applied_monitoring_exceeds_cap(tmp_path: Path):
    store = Store(tmp_path / "active-monitor-cap.sqlite3")
    try:
        team_id = store.save_workforce("Synthetic team", [{"role": "Reviewer", "prompt": "Review local data"}], "")
        team = next(item for item in store.workforce() if item["id"] == team_id)
        with store.db:
            for index in range(101):
                store.db.execute("""INSERT INTO workforce_improvement_proposals
                    (id,workforce_id,agent_id,source_revision,agent_role,signal,proposed_instruction,
                     evidence_json,state,applied_revision,created,updated)
                    VALUES (?,?,?,?,?,'retry_pressure','Review only','{}','applied',?,?,?)""",
                    (str(uuid.uuid4()), team_id, str(uuid.uuid4()), team["revision"], "Reviewer",
                     team["revision"], float(index), float(index)))
        overview = store.workforce_learning_overview()
        assert len(overview["improvement_proposals"]) == 100
        assert all(item["active_on_current_revision"] for item in overview["improvement_proposals"])
        assert any("cannot show every active revision" in text for text in overview["limitations"])
    finally:
        store.db.close()


def test_generated_improvement_apply_requires_fresh_exact_outcome_evidence(tmp_path: Path):
    path = tmp_path / "fresh-improvement.sqlite3"
    store = Store(path)
    service = TaskService(Settings(), store=store)
    try:
        team_id = service.save_workforce("Measured local team", [{"role": "Reviewer", "prompt": "Original instruction"}], "")
        team = next(item for item in store.workforce() if item["id"] == team_id)
        parent = store.create_job("synthetic parent")
        children = []

        def outcome(state: str) -> str:
            child = store.create_job("private synthetic task", parent_job_id=parent,
                policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                        "workforce_name": team["name"], "workforce_revision": team["revision"]},
                delegation_role="Reviewer")
            assert store.finish_job(child, state, result="private synthetic result" if state == "completed" else None,
                                    error="private synthetic failure" if state == "failed" else None)
            children.append(child)
            return child

        for state in ("failed", "failed", "completed"):
            outcome(state)
        proposal_id = store.generate_workforce_improvement_proposals()[0]
        original = store.workforce_improvement_proposal(proposal_id)
        assert original["evidence"]["settled_tasks"] == 3
        outcome("completed")
        current = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                       if item["id"] == proposal_id)
        assert current["evidence_current"] is False
        with pytest.raises(ValueError, match="evidence changed"):
            store.decide_workforce_improvement_proposal(proposal_id, "approved", original["evidence_sha256"])
        refreshed = store.decide_workforce_improvement_proposal(proposal_id, "refresh", original["evidence_sha256"])
        assert refreshed["state"] == "pending" and refreshed["evidence"]["settled_tasks"] == 4
        assert store.decide_workforce_improvement_proposal(proposal_id, "approved", refreshed["evidence_sha256"])["state"] == "approved"

        store.record_usage(children[0], "synthetic-provider", "synthetic-model", 12, 8)
        changed = [dict(team["tasks"][0], prompt=original["proposed_instruction"])]
        with pytest.raises(ValueError, match="evidence changed"):
            service.update_workforce(team_id, team["name"], changed, team["shared_context"], team["revision"], proposal_id)
        assert next(item for item in store.workforce() if item["id"] == team_id)["revision"] == team["revision"]
        assert store.workforce_improvement_proposal(proposal_id)["state"] == "approved"
        refreshed = store.decide_workforce_improvement_proposal(proposal_id, "refresh", refreshed["evidence_sha256"])
        assert refreshed["state"] == "pending"
        assert refreshed["evidence"]["provider_reported_token_samples"] == 1
        assert "private synthetic" not in json.dumps(refreshed)
        approve_current_improvement(store, proposal_id)
        service.update_workforce(team_id, team["name"], changed, team["shared_context"], team["revision"], proposal_id)
        applied = store.workforce_improvement_proposal(proposal_id)
        assert applied["state"] == "applied" and applied["applied_revision"]
        assert next(item for item in store.workforce() if item["id"] == team_id)["revision"] == applied["applied_revision"]
        history = store.workforce_improvement_history(proposal_id)
        assert [item["kind"] for item in history["events"]] == [
            "generated", "refreshed", "approved", "refreshed", "approved", "applied"]
        assert [item["evidence"]["settled_tasks"] for item in history["events"] if "evidence" in item] == [3, 4, 4]
        assert history["events"][3]["approval_revoked"] is True
        assert history["events"][-1]["applied_revision"] == applied["applied_revision"]
        assert history["truncated"] is False and history["historical_baseline_recorded"] is True
        assert "private synthetic" not in json.dumps(history)
    finally:
        service.close()
        store.db.close()
    reopened = Store(path)
    try:
        assert reopened.workforce_improvement_history(proposal_id) == history
        with reopened.db:
            reopened.db.executemany("INSERT INTO events(task_id,kind,detail,created) VALUES (?,?,?,?)",
                [(proposal_id, "workforce_improvement_approved",
                  json.dumps({"evidence_sha256": applied["evidence_sha256"]}), time.time()) for _ in range(101)])
        bounded = reopened.workforce_improvement_history(proposal_id)
        assert len(bounded["events"]) == 100 and bounded["truncated"] is True
        assert bounded["older_cursor"] == bounded["events"][0]["id"]
        earlier = reopened.workforce_improvement_history(proposal_id, before=bounded["older_cursor"])
        assert earlier["older_cursor"] is None
        assert earlier["events"][0]["kind"] == "generated"
        assert len({event["id"] for event in earlier["events"] + bounded["events"]}) == 107
        with pytest.raises(ValueError, match="cursor"):
            reopened.workforce_improvement_history(proposal_id, before=True)
        assert bounded["historical_baseline_recorded"] is True
        assert all(item["kind"] != "generated" for item in bounded["events"])
        with reopened.db:
            reopened.db.execute("INSERT INTO events(task_id,kind,detail,created) VALUES (?,?,?,?)",
                (proposal_id, "workforce_improvement_refreshed",
                 json.dumps({"evidence": {"private_prompt": "private synthetic task"}, "evidence_sha256": "0" * 64,
                             "previous_evidence_sha256": "0" * 64, "approval_revoked": False}), time.time()))
        with pytest.raises(ValueError, match="invalid aggregate evidence") as invalid:
            reopened.workforce_improvement_history(proposal_id)
        assert "private synthetic task" not in str(invalid.value)
    finally:
        reopened.db.close()


@pytest.mark.parametrize("extra_edit", ["name", "context", "other_prompt", "target_model", "target_tools", "target_extra", "reorder"])
def test_generated_improvement_attribution_requires_only_the_approved_instruction_change(tmp_path: Path, extra_edit: str):
    store = Store(tmp_path / f"proposal-exact-change-{extra_edit}.sqlite3")
    service = TaskService(Settings(), store=store)
    try:
        team_id = service.save_workforce("Synthetic reviewers", [
            {"role": "Reviewer", "prompt": "Original review", "model": None, "allowed_tools": []},
            {"role": "Verifier", "prompt": "Original verification", "model": None, "allowed_tools": []},
        ], "Original context")
        team = next(item for item in store.workforce() if item["id"] == team_id)
        parent = store.create_job("synthetic parent")
        for index in range(3):
            child = store.create_job(f"private synthetic prompt {index}", parent_job_id=parent,
                policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                        "workforce_name": team["name"], "workforce_revision": team["revision"]},
                delegation_role="Reviewer")
            assert store.finish_job(child, "failed", error="synthetic failure")
        created = store.generate_workforce_improvement_proposals()
        assert len(created) == 1
        proposal = approve_current_improvement(store, created[0])
        tasks = [dict(item) for item in team["tasks"]]
        tasks[0]["prompt"] = proposal["proposed_instruction"]
        name, context = team["name"], team["shared_context"]
        if extra_edit == "name":
            name = "Different team name"
        elif extra_edit == "context":
            context = "Different shared context"
        elif extra_edit == "other_prompt":
            tasks[1]["prompt"] = "Changed verification"
        elif extra_edit == "target_model":
            tasks[0]["model"] = "unreviewed-model"
        elif extra_edit == "target_tools":
            tasks[0]["allowed_tools"] = ["read_file"]
        elif extra_edit == "target_extra":
            tasks[0]["new_scope"] = "unexpected"
        else:
            tasks.reverse()

        with pytest.raises(ValueError, match="only Workforce change"):
            store.update_workforce(team_id, name, tasks, context, team["revision"], proposal["id"])
        unchanged = next(item for item in store.workforce() if item["id"] == team_id)
        assert unchanged["revision"] == team["revision"]
        assert store.workforce_improvement_proposal(proposal["id"])["state"] == "approved"
        assert all("private synthetic prompt" not in str(item) for item in store.workforce_history(team_id)["versions"])

        exact_tasks = [dict(item) for item in team["tasks"]]
        exact_tasks[0]["prompt"] = proposal["proposed_instruction"]
        service.update_workforce(team_id, team["name"], exact_tasks, team["shared_context"], team["revision"], proposal["id"])
        applied = next(item for item in store.workforce() if item["id"] == team_id)
        assert applied["revision"] != team["revision"]
        assert applied["tasks"][1] == team["tasks"][1]
        assert store.workforce_improvement_proposal(proposal["id"])["state"] == "applied"
    finally:
        service.close()
        store.db.close()


def test_manually_superseded_improvement_retains_history_without_current_rollback_signal(tmp_path: Path):
    store = Store(tmp_path / "superseded-improvement.sqlite3")
    service = TaskService(Settings(), store=store)
    try:
        team_id = service.save_workforce("Synthetic review team", [{"role": "Reviewer", "prompt": "Original review",
            "model": None, "allowed_tools": []}], "")
        source = next(item for item in store.workforce() if item["id"] == team_id)
        agent_id = source["tasks"][0]["agent_id"]

        def record_outcomes(revision: str, outcomes: tuple[str, ...]) -> None:
            parent = store.create_job("synthetic parent")
            for index, outcome in enumerate(outcomes):
                child = store.create_job(f"private synthetic work {index}", parent_job_id=parent,
                    policy={"agent_id": agent_id, "workforce_id": team_id,
                            "workforce_name": source["name"], "workforce_revision": revision},
                    delegation_role="Reviewer")
                assert store.finish_job(child, outcome, result="private result" if outcome == "completed" else None,
                                        error="synthetic failure" if outcome == "failed" else None)

        record_outcomes(source["revision"], ("failed", "failed", "completed"))
        created = store.generate_workforce_improvement_proposals()
        assert len(created) == 1
        proposal = approve_current_improvement(store, created[0])
        approved_tasks = [dict(source["tasks"][0], prompt=proposal["proposed_instruction"])]
        service.update_workforce(team_id, source["name"], approved_tasks, source["shared_context"],
                                 source["revision"], proposal["id"])
        applied = next(item for item in store.workforce() if item["id"] == team_id)
        record_outcomes(applied["revision"], ("failed", "failed", "failed"))
        before = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                      if item["id"] == proposal["id"])
        assert before["active_on_current_revision"] is True
        assert before["deterioration_signal"] is True
        assert before["comparison"]["deterioration_reasons"] == ["failure_rate"]

        manual_tasks = [dict(applied["tasks"][0], prompt="Owner manually changed the review instruction")]
        service.update_workforce(team_id, applied["name"], manual_tasks, applied["shared_context"],
                                 applied["revision"])
        historical = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                          if item["id"] == proposal["id"])
        assert historical["state"] == "applied" and historical["applied_revision"] == applied["revision"]
        assert historical["active_on_current_revision"] is False
        assert historical["deterioration_signal"] is False
        assert historical["comparison"] == before["comparison"]
        assert historical["follow_up"] == before["follow_up"]
        assert "private synthetic work" not in json.dumps(historical)
        assert "private result" not in json.dumps(historical)
    finally:
        service.close()
        store.db.close()


def test_applied_improvement_surfaces_measured_efficiency_regression_for_owner_rollback(tmp_path: Path):
    store = Store(tmp_path / "efficiency-monitoring.sqlite3")
    service = TaskService(Settings(), store=store)
    team_id = service.save_workforce("Measured local team", [{"role": "Reviewer", "prompt": "Original review instruction",
        "model": None, "allowed_tools": []}], "")
    team = next(item for item in store.workforce() if item["id"] == team_id)
    agent_id = team["tasks"][0]["agent_id"]

    def record_three(revision: str, *, attempts: int, duration: int, tokens: int) -> list[str]:
        parent = store.create_job("synthetic parent")
        children = []
        for index in range(3):
            child = store.create_job(f"private task {index}", parent_job_id=parent,
                policy={"agent_id": agent_id, "workforce_id": team_id,
                        "workforce_name": team["name"], "workforce_revision": revision},
                delegation_role="Reviewer")
            assert store.finish_job(child, "completed", result=f"private result {index}")
            store.db.execute("UPDATE jobs SET attempts=?,started=?,finished=? WHERE id=?",
                             (attempts, 1000.0, 1000.0 + duration, child))
            store.record_usage(child, "synthetic-provider", "synthetic-model", tokens // 2, tokens - tokens // 2)
            children.append(child)
        return children

    try:
        record_three(team["revision"], attempts=2, duration=5, tokens=100)
        created = store.generate_workforce_improvement_proposals()
        assert len(created) == 1
        proposal = store.workforce_improvement_proposal(created[0])
        assert proposal["signal"] == "retry_pressure"
        approve_current_improvement(store, proposal["id"])
        changed_tasks = [dict(team["tasks"][0], prompt=proposal["proposed_instruction"])]
        service.update_workforce(team_id, team["name"], changed_tasks, team["shared_context"],
                                 team["revision"], proposal["id"])
        revised = next(item for item in store.workforce() if item["id"] == team_id)
        follow_up_ids = record_three(revised["revision"], attempts=1, duration=20, tokens=300)

        monitored = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                         if item["id"] == proposal["id"])
        assert monitored["state"] == "applied"
        assert monitored["comparison"]["status"] == "observational"
        assert monitored["comparison"]["failed_rate_delta"] == 0
        assert monitored["comparison"]["average_duration_seconds_delta"] == 15
        assert monitored["comparison"]["average_tokens_per_task_delta"] == 200
        assert monitored["comparison"]["baseline_token_tasks"] == 3
        assert monitored["comparison"]["follow_up_token_tasks"] == 3
        assert monitored["comparison"]["deterioration_reasons"] == ["duration", "provider_reported_tokens"]
        assert monitored["deterioration_signal"] is True
        assert "private task" not in json.dumps(monitored)
        assert "private result" not in json.dumps(monitored)

        # A different model for even one fully reported task makes the token
        # movement incomparable; the independent duration signal still stands.
        with store.db:
            store.db.execute("UPDATE usage SET model=? WHERE task_id=?", ("other-synthetic-model", follow_up_ids[0]))
        mixed_route = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                           if item["id"] == proposal["id"])
        assert mixed_route["comparison"]["token_route_comparable"] is False
        assert mixed_route["comparison"]["average_tokens_per_task_delta"] is None
        assert mixed_route["comparison"]["deterioration_reasons"] == ["duration"]
        with store.db:
            store.db.execute("UPDATE usage SET model=? WHERE task_id=?", ("synthetic-model", follow_up_ids[0]))

        # Unrelated later delegated work must not erase this exact revision's
        # observed regression from the proposal monitor's bounded follow-up.
        unrelated_parent = store.create_job("unrelated synthetic parent")
        for index in range(505):
            unrelated = store.create_job(f"unrelated private task {index}", parent_job_id=unrelated_parent,
                                         delegation_role="Other specialist")
            assert store.finish_job(unrelated, "completed", result="unrelated private result")
            store.record_usage(unrelated, "synthetic", "local", 1000, 200)
        crowded = store.workforce_learning_overview()
        assert crowded["sampled_tasks"] == crowded["sampled_task_limit"] == 500
        assert not any(agent["workforce_revision"] == revised["revision"] for agent in crowded["agents"])
        monitored = next(item for item in crowded["improvement_proposals"] if item["id"] == proposal["id"])
        assert monitored["follow_up"]["settled_tasks"] == 3
        assert monitored["comparison"]["average_duration_seconds_delta"] == 15
        assert monitored["comparison"]["average_tokens_per_task_delta"] == 200
        assert monitored["comparison"]["follow_up_sample_limit"] == 100
        assert monitored["comparison"]["follow_up_sample_truncated"] is False
        assert monitored["deterioration_signal"] is True
        assert "unrelated private" not in json.dumps(monitored)

        store.db.execute("DELETE FROM usage WHERE task_id=?", (follow_up_ids[0],))
        store.db.commit()
        partial = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                       if item["id"] == proposal["id"])
        assert partial["comparison"]["follow_up_token_tasks"] == 2
        assert partial["comparison"]["average_tokens_per_task_delta"] is None
        assert partial["comparison"]["deterioration_reasons"] == ["duration"]
        assert partial["deterioration_signal"] is True

        # Cancelled usage must not impersonate the missing settled sample.
        cancelled = store.create_job("private cancelled work", parent_job_id=store.create_job("synthetic parent"),
            policy={"agent_id": agent_id, "workforce_id": team_id,
                    "workforce_name": team["name"], "workforce_revision": revised["revision"]},
            delegation_role="Reviewer")
        assert store.finish_job(cancelled, "cancelled")
        store.record_usage(cancelled, "synthetic-provider", "synthetic-model", 500, 500)
        with_cancelled = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                              if item["id"] == proposal["id"])
        assert with_cancelled["follow_up"]["settled_tasks"] == 3
        assert with_cancelled["comparison"]["follow_up_token_tasks"] == 2
        assert with_cancelled["comparison"]["average_tokens_per_task_delta"] is None

        store.record_usage(follow_up_ids[0], "synthetic-provider", "synthetic-model", 150, 150)
        restored_usage = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                              if item["id"] == proposal["id"])
        assert restored_usage["comparison"]["average_tokens_per_task_delta"] == 200
        extra = store.create_job("private unreported settled work", parent_job_id=store.create_job("synthetic parent"),
            policy={"agent_id": agent_id, "workforce_id": team_id,
                    "workforce_name": team["name"], "workforce_revision": revised["revision"]},
            delegation_role="Reviewer")
        assert store.finish_job(extra, "completed", result="private result")
        incomplete = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                          if item["id"] == proposal["id"])
        assert incomplete["follow_up"]["settled_tasks"] == 4
        assert incomplete["comparison"]["follow_up_token_tasks"] == 3
        assert incomplete["comparison"]["average_tokens_per_task_delta"] is None

        # The owner may leave a confirmation dialog open while another task
        # settles. A recommended restore must bind to the evidence reviewed,
        # even when the same deterioration signal remains visible.
        reviewed_digest = incomplete["rollback_review_sha256"]
        later = store.create_job("private later task", parent_job_id=store.create_job("synthetic parent"),
            policy={"agent_id": agent_id, "workforce_id": team_id,
                    "workforce_name": team["name"], "workforce_revision": revised["revision"]},
            delegation_role="Reviewer")
        assert store.finish_job(later, "completed", result="private later result")
        with pytest.raises(ValueError, match="evidence changed"):
            service.restore_workforce(team_id, team["revision"], revised["revision"],
                proposal["id"], reviewed_digest)
        assert next(item for item in store.workforce() if item["id"] == team_id)["revision"] == revised["revision"]
        assert store.workforce_improvement_proposal(proposal["id"])["state"] == "applied"

        refreshed = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                         if item["id"] == proposal["id"])
        assert refreshed["deterioration_signal"] is True
        assert refreshed["rollback_review_sha256"] != reviewed_digest
        with pytest.raises(ValueError, match="evidence changed"):
            service.restore_workforce(team_id, team["revision"], revised["revision"],
                proposal["id"], "0" * 64)
        restored = service.restore_workforce(team_id, team["revision"], revised["revision"],
            proposal["id"], refreshed["rollback_review_sha256"])
        assert restored["revision"] != revised["revision"]
        assert store.workforce_improvement_proposal(proposal["id"])["state"] == "rolled_back"
        after_rollback = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                              if item["id"] == proposal["id"])
        assert after_rollback["comparison"]["deterioration_reasons"] == []
        assert after_rollback["deterioration_signal"] is False
    finally:
        service.close()
        store.db.close()


def test_adaptive_token_comparison_requires_complete_baseline_usage(tmp_path: Path):
    store = Store(tmp_path / "baseline-usage.sqlite3")
    service = TaskService(Settings(), store=store)
    try:
        team_id = service.save_workforce("Synthetic reviewers", [{"role": "Reviewer", "prompt": "Original"}], "")
        team = next(item for item in store.workforce() if item["id"] == team_id)
        agent_id = team["tasks"][0]["agent_id"]

        def record(revision: str, states: tuple[str, ...], reported: int) -> None:
            parent = store.create_job("synthetic parent")
            for index, state in enumerate(states):
                child = store.create_job("private synthetic task", parent_job_id=parent,
                    policy={"agent_id": agent_id, "workforce_id": team_id,
                            "workforce_revision": revision}, delegation_role="Reviewer")
                assert store.finish_job(child, state, error="synthetic" if state == "failed" else None)
                if index < reported:
                    store.record_usage(child, "synthetic-provider", "synthetic-model", 50, 50)

        record(team["revision"], ("failed", "failed", "completed"), 2)
        proposal_id = store.generate_workforce_improvement_proposals()[0]
        proposal = approve_current_improvement(store, proposal_id)
        tasks = [dict(team["tasks"][0], prompt=proposal["proposed_instruction"])]
        service.update_workforce(team_id, team["name"], tasks, team["shared_context"],
                                 team["revision"], proposal_id)
        applied = next(item for item in store.workforce() if item["id"] == team_id)
        record(applied["revision"], ("completed", "completed", "completed"), 3)
        monitored = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                         if item["id"] == proposal_id)
        assert monitored["comparison"]["baseline_token_tasks"] == 2
        assert monitored["comparison"]["follow_up_token_tasks"] == 3
        assert monitored["comparison"]["average_tokens_per_task_delta"] is None
        assert "provider_reported_tokens" not in monitored["comparison"]["deterioration_reasons"]
    finally:
        service.close()
        store.db.close()


def test_applied_revision_follow_up_is_bounded_to_latest_settled_tasks(tmp_path: Path):
    store = Store(tmp_path / "bounded-proposal-follow-up.sqlite3")
    try:
        key = ("synthetic-team", "synthetic-agent", "a" * 64)
        parent = store.create_job("synthetic parent")
        for index in range(101):
            child = store.create_job(f"private prompt {index}", parent_job_id=parent,
                policy={"workforce_id": key[0], "agent_id": key[1],
                        "workforce_revision": key[2], "workforce_name": "Synthetic team"},
                delegation_role="Reviewer")
            assert store.finish_job(child, "completed", result=f"private result {index}")
            store.record_usage(child, "synthetic-provider", "synthetic-model", 1, index + 1)
        wrong_role = store.create_job("private wrong-role task", parent_job_id=parent,
            policy={"workforce_id": key[0], "agent_id": key[1],
                    "workforce_revision": key[2]}, delegation_role="Different role")
        assert store.finish_job(wrong_role, "completed", result="private wrong-role result")
        store.record_usage(wrong_role, "synthetic-provider", "synthetic-model", 5000, 5000)
        malformed = store.create_job("private malformed policy", parent_job_id=parent,
                                     delegation_role="Reviewer")
        store.db.execute("UPDATE jobs SET policy_json='{' WHERE id=?", (malformed,))
        assert store.finish_job(malformed, "completed", result="private malformed result")
        proposal = {"workforce_id": key[0], "agent_id": key[1], "applied_revision": key[2],
                    "state": "applied", "agent_role": "Reviewer"}
        result = store._exact_proposal_followups([proposal])[key]
        assert result["sample_truncated"] is True
        assert result["observed_tasks"] == result["settled_tasks"] == 100
        assert result["provider_reported_token_samples"] == 100
        assert result["provider_reported_tokens"] == sum(index + 2 for index in range(1, 101))
        assert "private prompt" not in json.dumps(result)
        assert "private result" not in json.dumps(result)
    finally:
        store.db.close()


def test_workforce_dashboard_usage_reads_only_selected_recent_tasks(tmp_path: Path):
    store = Store(tmp_path / "bounded-dashboard-usage.sqlite3")
    try:
        team_id = store.save_workforce("Usage team", [{"role": "Reviewer", "prompt": "Review"}], "")
        team = next(item for item in store.workforce() if item["id"] == team_id)
        parent = store.create_job("synthetic parent")
        def child(label: str) -> str:
            return store.create_job(label, parent_job_id=parent,
                policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                        "workforce_name": team["name"], "workforce_revision": team["revision"]},
                delegation_role="Reviewer")
        old = child("private old task")
        store.record_usage(old, "synthetic-provider", "synthetic-model", 1000, 2000)
        recent = child("private recent task")
        store.record_usage(recent, "synthetic-provider", "synthetic-model", 7, 5)
        store.record_usage(recent, "synthetic-provider", "synthetic-model", 3, 2)
        item = store.workforce_learning_overview(limit=1)["agents"][0]
        assert item["observed_tasks"] == 1
        assert item["provider_reported_tokens"] == 17
        assert item["provider_reported_token_samples"] == 1
        store.db.execute("UPDATE jobs SET updated=123 WHERE id IN (?,?)", (old, recent))
        tied = store.workforce_learning_overview(limit=1)["agents"][0]
        assert tied["observed_tasks"] == 1
        assert tied["provider_reported_tokens"] == (3000 if old > recent else 17)
        assert tied["provider_reported_token_samples"] == 1
    finally:
        store.db.close()


def test_settled_workforce_execution_generates_proposal_automatically(tmp_path: Path):
    store = Store(tmp_path / "automatic-improvement.sqlite3")
    service = TaskService(Settings(), store=store, executor=lambda prompt, _session: (_ for _ in ()).throw(RuntimeError("synthetic failure")) if "fail" in prompt else "synthetic success")
    team_id = service.save_workforce("Automatic team", [{"role": "Verifier", "prompt": "Verify"}], "")
    team = next(item for item in store.workforce() if item["id"] == team_id)
    parent = store.create_job("synthetic parent")
    for prompt in ("fail one", "fail two", "succeed"):
        child = store.create_job(prompt, parent_job_id=parent,
            policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                    "workforce_name": team["name"], "workforce_revision": team["revision"]},
            delegation_role="Verifier")
        service._run(child)
    overview = store.workforce_learning_overview()
    assert len(overview["improvement_proposals"]) == 1
    assert overview["improvement_proposals"][0]["state"] == "pending"
    service.close()
    store.db.close()


def test_repeated_low_owner_ratings_generate_review_only_revision_bound_proposal(tmp_path: Path):
    store = Store(tmp_path / "rating-driven-improvements.sqlite3")
    team_id = store.save_workforce("Rated team", [{"role": "Reviewer", "prompt": "Original instruction"}], "")
    team = next(item for item in store.workforce() if item["id"] == team_id)
    parent = store.create_job("synthetic parent")
    for index, rating in enumerate((2, 2, 3)):
        child = store.create_job(f"private synthetic prompt {index}", parent_job_id=parent,
            policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                    "workforce_name": team["name"], "workforce_revision": team["revision"]},
            delegation_role="Reviewer")
        assert store.finish_job(child, "completed", result="private synthetic result")
        store.evaluate_task_learning(child, rating, "private synthetic owner feedback", "")

    overview = store.workforce_learning_overview()
    opportunity = next(item for item in overview["improvement_opportunities"] if item["team_id"] == team_id)
    assert opportunity["signal"] == "low_user_ratings"
    proposal = next(item for item in overview["improvement_proposals"] if item["workforce_id"] == team_id)
    assert proposal["state"] == "pending" and proposal["source_revision"] == team["revision"]
    assert proposal["evidence"]["rating_count"] == 3
    assert proposal["evidence"]["average_user_rating"] == 2.33
    assert proposal["evidence"]["low_rating_signal"] is True
    assert "private synthetic" not in json.dumps(proposal)
    assert store.generate_workforce_improvement_proposals() == []
    store.db.close()


def test_improvement_approval_fails_when_owner_rating_signal_disappears(tmp_path: Path):
    store = Store(tmp_path / "withdrawn-rating-signal.sqlite3")
    try:
        team_id = store.save_workforce("Rated local team", [{"role": "Reviewer", "prompt": "Original instruction"}], "")
        team = next(item for item in store.workforce() if item["id"] == team_id)
        parent = store.create_job("synthetic parent")
        for rating in (2, 2, 2):
            child = store.create_job("private synthetic rating task", parent_job_id=parent,
                policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                        "workforce_name": team["name"], "workforce_revision": team["revision"]},
                delegation_role="Reviewer")
            assert store.finish_job(child, "completed", result="private synthetic rating result")
            store.evaluate_task_learning(child, rating, "private owner feedback", "")
        proposal = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                        if item["workforce_id"] == team_id and item["signal"] == "low_user_ratings")
        assert proposal["evidence_current"] is True
        later = store.create_job("private later rating task", parent_job_id=parent,
            policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                    "workforce_name": team["name"], "workforce_revision": team["revision"]},
            delegation_role="Reviewer")
        assert store.finish_job(later, "completed", result="private later rating result")
        store.evaluate_task_learning(later, 5, "private later feedback", "")
        current = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                       if item["id"] == proposal["id"])
        assert current["evidence_current"] is False
        with pytest.raises(ValueError, match="signal or Workforce revision is no longer current"):
            store.decide_workforce_improvement_proposal(proposal["id"], "approved", proposal["evidence_sha256"])
        with pytest.raises(ValueError, match="signal or Workforce revision is no longer current"):
            store.decide_workforce_improvement_proposal(proposal["id"], "refresh", proposal["evidence_sha256"])
        assert store.workforce_improvement_proposal(proposal["id"])["state"] == "pending"
        with pytest.raises(ValueError, match="exact reviewed improvement evidence"):
            store.decide_workforce_improvement_proposal(proposal["id"], "rejected")
        with pytest.raises(ValueError, match="proposal evidence changed"):
            store.decide_workforce_improvement_proposal(proposal["id"], "rejected", "0" * 64, "insufficient_evidence")
        with pytest.raises(ValueError, match="fixed rejection reason"):
            store.decide_workforce_improvement_proposal(proposal["id"], "rejected", proposal["evidence_sha256"])
        with pytest.raises(ValueError, match="fixed rejection reason"):
            store.decide_workforce_improvement_proposal(proposal["id"], "rejected", proposal["evidence_sha256"], ["private text"])
        rejected = store.decide_workforce_improvement_proposal(proposal["id"], "rejected", proposal["evidence_sha256"], "insufficient_evidence")
        assert rejected["state"] == "rejected"
        history = store.workforce_improvement_history(proposal["id"])["events"]
        assert history[-1]["reason_category"] == "insufficient_evidence"
        assert [item["kind"] for item in history] == [
            "generated", "rejected"]
    finally:
        store.db.close()


def test_owner_can_withdraw_stale_approved_improvement_without_applying_it(tmp_path: Path):
    path = tmp_path / "withdraw-approved.sqlite3"
    store = Store(path)
    try:
        team_id = store.save_workforce("Rated local team", [{"role": "Reviewer", "prompt": "Original instruction"}], "")
        team = next(item for item in store.workforce() if item["id"] == team_id)
        parent = store.create_job("synthetic parent")
        for rating in (2, 2, 2):
            child = store.create_job("private synthetic rating task", parent_job_id=parent,
                policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                        "workforce_name": team["name"], "workforce_revision": team["revision"]},
                delegation_role="Reviewer")
            assert store.finish_job(child, "completed", result="private synthetic rating result")
            store.evaluate_task_learning(child, rating, "private owner feedback", "")
        proposal = next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                        if item["workforce_id"] == team_id and item["signal"] == "low_user_ratings")
        approved = store.decide_workforce_improvement_proposal(proposal["id"], "approved", proposal["evidence_sha256"])
        later = store.create_job("private later rating task", parent_job_id=parent,
            policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                    "workforce_name": team["name"], "workforce_revision": team["revision"]},
            delegation_role="Reviewer")
        assert store.finish_job(later, "completed", result="private later rating result")
        store.evaluate_task_learning(later, 5, "private later feedback", "")
        assert next(item for item in store.workforce_learning_overview()["improvement_proposals"]
                    if item["id"] == proposal["id"])["evidence_current"] is False
        with pytest.raises(ValueError, match="proposal evidence changed"):
            store.decide_workforce_improvement_proposal(proposal["id"], "withdraw", "0" * 64)
        with pytest.raises(ValueError, match="signal or Workforce revision is no longer current"):
            store.decide_workforce_improvement_proposal(proposal["id"], "refresh", approved["evidence_sha256"])
        withdrawn = store.decide_workforce_improvement_proposal(proposal["id"], "withdraw", approved["evidence_sha256"])
        assert withdrawn["state"] == "rejected"
        assert [event["kind"] for event in store.workforce_improvement_history(proposal["id"])["events"]] == [
            "generated", "approved", "withdrawn"]
        with pytest.raises(ValueError, match="no longer reviewable"):
            store.decide_workforce_improvement_proposal(proposal["id"], "withdraw", approved["evidence_sha256"])
        revised_tasks = [dict(item, prompt=withdrawn["proposed_instruction"]) for item in team["tasks"]]
        with pytest.raises(ValueError, match="no longer valid"):
            store.update_workforce(team_id, team["name"], revised_tasks, team["shared_context"],
                                   team["revision"], proposal["id"])
        assert next(item for item in store.workforce() if item["id"] == team_id)["revision"] == team["revision"]
    finally:
        store.db.close()
    reopened = Store(path)
    try:
        assert reopened.workforce_improvement_proposal(proposal["id"])["state"] == "rejected"
        assert "private synthetic" not in json.dumps(reopened.workforce_improvement_history(proposal["id"]))
    finally:
        reopened.db.close()


def test_unrelated_task_volume_does_not_invalidate_exact_agent_improvement_review(tmp_path: Path):
    store = Store(tmp_path / "exact-improvement-review.sqlite3")
    service = TaskService(Settings(), store=store)
    try:
        team_id = service.save_workforce("Measured local team", [{"role": "Reviewer", "prompt": "Original instruction"}], "")
        team = next(item for item in store.workforce() if item["id"] == team_id)
        agent_id = team["tasks"][0]["agent_id"]
        parent = store.create_job("synthetic parent")

        def exact_outcome(state: str) -> None:
            child = store.create_job("private exact task", parent_job_id=parent,
                policy={"agent_id": agent_id, "workforce_id": team_id,
                        "workforce_name": team["name"], "workforce_revision": team["revision"]},
                delegation_role="Reviewer")
            assert store.finish_job(child, state, result="private result" if state == "completed" else None,
                                    error="private failure" if state == "failed" else None)

        for state in ("failed", "failed", "completed"):
            exact_outcome(state)
        proposal_id = store.generate_workforce_improvement_proposals()[0]
        original = store.workforce_improvement_proposal(proposal_id)
        unrelated_parent = store.create_job("unrelated synthetic parent")
        for index in range(505):
            unrelated = store.create_job(f"unrelated private task {index}", parent_job_id=unrelated_parent,
                policy={"agent_id": "different-agent", "workforce_id": "different-team",
                        "workforce_revision": "different-revision"}, delegation_role="Reviewer")
            assert store.finish_job(unrelated, "completed", result="unrelated private result")
        crowded = store.workforce_learning_overview()
        assert crowded["sampled_tasks"] == crowded["sampled_task_limit"] == 500
        assert not any(item["agent_id"] == agent_id for item in crowded["agents"])
        pending = next(item for item in crowded["improvement_proposals"] if item["id"] == proposal_id)
        assert pending["evidence_current"] is True
        assert pending["evidence_sha256"] == original["evidence_sha256"]
        assert store.decide_workforce_improvement_proposal(proposal_id, "approved", pending["evidence_sha256"])["state"] == "approved"

        exact_outcome("completed")
        revised_tasks = [dict(team["tasks"][0], prompt=original["proposed_instruction"])]
        with pytest.raises(ValueError, match="evidence changed"):
            service.update_workforce(team_id, team["name"], revised_tasks, team["shared_context"], team["revision"], proposal_id)
        changed = next(item for item in store.workforce_learning_overview()["improvement_proposals"] if item["id"] == proposal_id)
        assert changed["evidence_current"] is False
        refreshed = store.decide_workforce_improvement_proposal(proposal_id, "refresh", changed["evidence_sha256"])
        assert refreshed["state"] == "pending" and refreshed["evidence"]["settled_tasks"] == 4
        store.decide_workforce_improvement_proposal(proposal_id, "approved", refreshed["evidence_sha256"])
        service.update_workforce(team_id, team["name"], revised_tasks, team["shared_context"], team["revision"], proposal_id)
        assert store.workforce_improvement_proposal(proposal_id)["state"] == "applied"
        assert "private" not in json.dumps(store.workforce_improvement_proposal(proposal_id)["evidence"])
    finally:
        service.close()
        store.db.close()


def test_improvement_proposal_schema_migration_backs_up_legacy_workforce(tmp_path: Path):
    path = tmp_path / "legacy-improvements.sqlite3"
    original = Store(path)
    team_id = original.save_workforce("Legacy team", [{"role": "Reader", "prompt": "Keep this data"}], "Context")
    original.db.execute("DROP TABLE workforce_improvement_proposals")
    original.db.commit()
    original.db.close()

    migrated = Store(path)
    backups = list(tmp_path.glob("legacy-improvements.sqlite3.pre-request-budget-*.bak"))
    assert len(backups) == 1
    backup = sqlite3.connect(backups[0])
    try:
        assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert backup.execute("SELECT name FROM workforce WHERE id=?", (team_id,)).fetchone()[0] == "Legacy team"
        assert backup.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='workforce_improvement_proposals'").fetchone() is None
    finally:
        backup.close()
    assert migrated.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='workforce_improvement_proposals'").fetchone()
    assert next(team for team in migrated.workforce() if team["id"] == team_id)["name"] == "Legacy team"
    migrated.db.close()


def test_low_rating_proposal_migration_backs_up_and_preserves_existing_data(tmp_path: Path):
    path = tmp_path / "legacy-rating-signal.sqlite3"
    original = Store(path)
    team_id = original.save_workforce("Legacy signal team", [{"role": "Reader", "prompt": "Keep this agent"}], "Context")
    team = next(item for item in original.workforce() if item["id"] == team_id)
    proposal_id = "legacy-proposal-0001"
    original.db.execute("""INSERT INTO workforce_improvement_proposals
        (id,workforce_id,agent_id,source_revision,agent_role,signal,proposed_instruction,evidence_json,state,created,updated)
        VALUES (?,?,?,?,?,'retry_pressure',?,'{}','pending',1,1)""",
        (proposal_id, team_id, team["tasks"][0]["agent_id"], team["revision"], "Reader", "Old proposal"))
    original.db.execute("ALTER TABLE workforce_improvement_proposals RENAME TO workforce_improvement_proposals_new")
    original.db.execute("""CREATE TABLE workforce_improvement_proposals (
        id TEXT PRIMARY KEY, workforce_id TEXT NOT NULL REFERENCES workforce(id) ON DELETE CASCADE,
        agent_id TEXT NOT NULL, source_revision TEXT NOT NULL, agent_role TEXT NOT NULL,
        signal TEXT NOT NULL CHECK(signal IN ('repeated_failures','retry_pressure')),
        proposed_instruction TEXT NOT NULL, evidence_json TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('pending','approved','rejected','applied','rolled_back')),
        applied_revision TEXT, created REAL NOT NULL, updated REAL NOT NULL,
        UNIQUE(workforce_id,agent_id,source_revision,signal))""")
    original.db.execute("""INSERT INTO workforce_improvement_proposals
        SELECT id,workforce_id,agent_id,source_revision,agent_role,signal,proposed_instruction,evidence_json,state,applied_revision,created,updated
        FROM workforce_improvement_proposals_new""")
    original.db.execute("DROP TABLE workforce_improvement_proposals_new")
    original.db.commit()
    original.db.close()

    migrated = Store(path)
    proposal = migrated.workforce_improvement_proposal(proposal_id)
    assert proposal and proposal["state"] == "pending" and proposal["proposed_instruction"] == "Old proposal"
    migrated.db.execute("""INSERT INTO workforce_improvement_proposals
        (id,workforce_id,agent_id,source_revision,agent_role,signal,proposed_instruction,evidence_json,state,created,updated)
        VALUES ('new-low-rating',?,?,?,'Reader','low_user_ratings','Review owner feedback','{}','pending',2,2)""",
        (team_id, team["tasks"][0]["agent_id"], team["revision"]))
    migrated.db.commit()
    backups = list(tmp_path.glob("legacy-rating-signal.sqlite3.pre-request-budget-*.bak"))
    assert len(backups) == 1
    backup = sqlite3.connect(backups[0])
    try:
        assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        old_schema = backup.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='workforce_improvement_proposals'").fetchone()[0]
        assert "low_user_ratings" not in old_schema
        assert backup.execute("SELECT id FROM workforce_improvement_proposals WHERE id=?", (proposal_id,)).fetchone()[0] == proposal_id
    finally:
        backup.close()
    restored_path = Store.restore(backups[0], tmp_path / "rollback-rating-signal.sqlite3")
    restored = sqlite3.connect(restored_path)
    try:
        assert restored.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert restored.execute("SELECT id FROM workforce_improvement_proposals WHERE id=?", (proposal_id,)).fetchone()[0] == proposal_id
    finally:
        restored.close()
    migrated.db.close()


def test_workforce_improvement_analysis_and_decision_api_require_local_authentication(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-proposal-api-token")
    store = Store(tmp_path / "proposal-api.sqlite3")
    service = TaskService(Settings(), store=store)
    team_id = service.save_workforce("API team", [{"role": "Analyst", "prompt": "Synthetic baseline"}], "")
    team = next(item for item in store.workforce() if item["id"] == team_id)
    parent = store.create_job("synthetic parent")
    for state in ("failed", "failed", "completed"):
        child = store.create_job("private API fixture text", parent_job_id=parent,
            policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                    "workforce_name": team["name"], "workforce_revision": team["revision"]},
            delegation_role="Analyst")
        store.finish_job(child, state, result="private API fixture result" if state == "completed" else None)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = service
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    headers = {"Authorization": "Bearer synthetic-proposal-api-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
    try:
        analyze = urllib.request.Request(f"{base}/v1/workforce/learning/proposals/analyze", data=b"{}", headers={"Origin": "tauri://localhost", "Content-Type": "application/json"}, method="POST")
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(analyze, timeout=3)
        assert denied.value.code == 401
        analyze = urllib.request.Request(f"{base}/v1/workforce/learning/proposals/analyze", data=b"{}", headers=headers, method="POST")
        with urllib.request.urlopen(analyze, timeout=3) as response:
            payload = json.load(response)
        proposal = next(item for item in payload["learning"]["improvement_proposals"] if item["workforce_id"] == team_id)
        assert payload["created"] == [proposal["id"]]
        assert "private API fixture" not in json.dumps(proposal)
        later = store.create_job("private later API fixture text", parent_job_id=parent,
            policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                    "workforce_name": team["name"], "workforce_revision": team["revision"]},
            delegation_role="Analyst")
        assert store.finish_job(later, "completed", result="private later API fixture result")
        missing_digest = urllib.request.Request(f"{base}/v1/workforce/learning/proposals/{proposal['id']}",
            data=json.dumps({"decision": "approved"}).encode(), headers=headers, method="POST")
        with pytest.raises(urllib.error.HTTPError) as unbound:
            urllib.request.urlopen(missing_digest, timeout=3)
        assert unbound.value.code == 400
        unbound.value.close()
        missing_reject_digest = urllib.request.Request(f"{base}/v1/workforce/learning/proposals/{proposal['id']}",
            data=json.dumps({"decision": "rejected"}).encode(), headers=headers, method="POST")
        with pytest.raises(urllib.error.HTTPError) as unbound_reject:
            urllib.request.urlopen(missing_reject_digest, timeout=3)
        assert unbound_reject.value.code == 400
        unbound_reject.value.close()
        decide = urllib.request.Request(f"{base}/v1/workforce/learning/proposals/{proposal['id']}",
            data=json.dumps({"decision": "approved", "expected_evidence_sha256": proposal["evidence_sha256"]}).encode(), headers=headers, method="POST")
        with pytest.raises(urllib.error.HTTPError) as stale:
            urllib.request.urlopen(decide, timeout=3)
        assert stale.value.code == 400
        stale.value.close()
        refresh = urllib.request.Request(f"{base}/v1/workforce/learning/proposals/{proposal['id']}",
            data=json.dumps({"decision": "refresh", "expected_evidence_sha256": proposal["evidence_sha256"]}).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(refresh, timeout=3) as response:
            refreshed = json.load(response)["proposal"]
        assert refreshed["state"] == "pending" and refreshed["evidence"]["settled_tasks"] == 4
        assert "private later API" not in json.dumps(refreshed)
        missing_reason = urllib.request.Request(f"{base}/v1/workforce/learning/proposals/{proposal['id']}",
            data=json.dumps({"decision": "rejected", "expected_evidence_sha256": refreshed["evidence_sha256"]}).encode(),
            headers=headers, method="POST")
        with pytest.raises(urllib.error.HTTPError) as unbound_reason:
            urllib.request.urlopen(missing_reason, timeout=3)
        assert unbound_reason.value.code == 400
        unbound_reason.value.close()
        with pytest.raises(urllib.error.HTTPError) as old_card:
            urllib.request.urlopen(decide, timeout=3)
        assert old_card.value.code == 400
        old_card.value.close()
        stale_reject = urllib.request.Request(f"{base}/v1/workforce/learning/proposals/{proposal['id']}",
            data=json.dumps({"decision": "rejected", "expected_evidence_sha256": proposal["evidence_sha256"],
                             "reason_category": "insufficient_evidence"}).encode(),
            headers=headers, method="POST")
        with pytest.raises(urllib.error.HTTPError) as old_reject_card:
            urllib.request.urlopen(stale_reject, timeout=3)
        assert old_reject_card.value.code == 400
        old_reject_card.value.close()
        decide = urllib.request.Request(f"{base}/v1/workforce/learning/proposals/{proposal['id']}",
            data=json.dumps({"decision": "approved", "expected_evidence_sha256": refreshed["evidence_sha256"]}).encode(),
            headers=headers, method="POST")
        with urllib.request.urlopen(decide, timeout=3) as response:
            decision = json.load(response)
        assert decision["proposal"]["id"] == proposal["id"] and decision["proposal"]["state"] == "approved"
        history_url = f"{base}/v1/workforce/learning/proposals/{proposal['id']}/history"
        with pytest.raises(urllib.error.HTTPError) as history_denied:
            urllib.request.urlopen(history_url, timeout=3)
        assert history_denied.value.code == 401
        history_denied.value.close()
        with urllib.request.urlopen(urllib.request.Request(history_url, headers=headers), timeout=3) as response:
            history = json.load(response)
        assert history["proposal_id"] == proposal["id"]
        assert [item["kind"] for item in history["events"]] == ["generated", "refreshed", "approved"]
        assert [item["evidence"]["settled_tasks"] for item in history["events"] if "evidence" in item] == [3, 4]
        assert "private API fixture" not in json.dumps(history)
        with urllib.request.urlopen(urllib.request.Request(
                f"{history_url}?before={history['events'][-1]['id']}", headers=headers), timeout=3) as response:
            earlier = json.load(response)
        assert [item["kind"] for item in earlier["events"]] == ["generated", "refreshed"]
        for bad in ("0", "-1", "1%20OR%201=1"):
            with pytest.raises(urllib.error.HTTPError) as invalid_cursor:
                urllib.request.urlopen(urllib.request.Request(f"{history_url}?before={bad}", headers=headers), timeout=3)
            assert invalid_cursor.value.code == 409
            invalid_cursor.value.close()
        missing_withdraw_digest = urllib.request.Request(f"{base}/v1/workforce/learning/proposals/{proposal['id']}",
            data=json.dumps({"decision": "withdraw"}).encode(), headers=headers, method="POST")
        with pytest.raises(urllib.error.HTTPError) as unbound_withdraw:
            urllib.request.urlopen(missing_withdraw_digest, timeout=3)
        assert unbound_withdraw.value.code == 400
        unbound_withdraw.value.close()
        withdraw = urllib.request.Request(f"{base}/v1/workforce/learning/proposals/{proposal['id']}",
            data=json.dumps({"decision": "withdraw", "expected_evidence_sha256": refreshed["evidence_sha256"]}).encode(),
            headers=headers, method="POST")
        with urllib.request.urlopen(withdraw, timeout=3) as response:
            withdrawn = json.load(response)["proposal"]
        assert withdrawn["id"] == proposal["id"] and withdrawn["state"] == "rejected"
        with urllib.request.urlopen(urllib.request.Request(history_url, headers=headers), timeout=3) as response:
            history = json.load(response)
        assert [item["kind"] for item in history["events"]] == ["generated", "refreshed", "approved", "withdrawn"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        service.close()
        store.db.close()
