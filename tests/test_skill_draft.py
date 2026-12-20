import hashlib
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from omnix.skills_manager import SkillsManager
from omnix.desktop_server import DesktopServer, Handler
from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


def test_draft_requires_approval_and_stays_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "empty"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    manager = SkillsManager(workspace)
    with pytest.raises(PermissionError):
        manager.create_draft("summarise-notes", "Summarise notes", "Read the selected note.", lambda _: False)
    assert not (workspace / ".omnix").exists()
    actions = []
    result = manager.create_draft("summarise-notes", "Summarise notes", "Read the selected note.", lambda action: actions.append(action) or True)
    content = (workspace / ".omnix" / "skills" / "summarise-notes" / "SKILL.md").read_bytes()
    assert hashlib.sha256(content).hexdigest() in actions[0]
    assert result.installed and not result.enabled
    assert manager.relevant_context("summarise-notes")[1] == []
    with pytest.raises(FileExistsError):
        manager.create_draft("summarise-notes", "Other", "Other", lambda _: True)
    assert (workspace / ".omnix" / "skills" / "summarise-notes" / "SKILL.md").read_bytes() == content


def test_revision_is_source_bound_separate_and_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "empty"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    manager = SkillsManager(workspace)
    source = manager.create_draft("notes-v1", "Summarise notes", "Read a selected note.", lambda _: True)
    before = (workspace / ".omnix" / "skills" / source.name / "SKILL.md").read_bytes()
    source_hash = manager.inspect(source.name)["sha256"]
    manager.set_enabled(source.name, True, source_hash)
    approvals = []
    revision = manager.stage_revision(source.name, source_hash, "notes-v2", "Summarise notes", "Read a selected note and cite it.", lambda action: approvals.append(action) or True)
    assert source_hash in approvals[0] and "notes-v2" in approvals[0]
    assert revision.name == "notes-v2" and not revision.enabled
    assert manager.inspect(source.name)["sha256"] == source_hash
    assert (workspace / ".omnix" / "skills" / source.name / "SKILL.md").read_bytes() == before
    assert [item.name for item in manager.active()] == [source.name]
    # The earlier copy can stage a restore, but never enables it automatically.
    restored = manager.stage_revision(source.name, source_hash, "notes-restore", "Summarise notes", "Read a selected note.", lambda _: True)
    assert not restored.enabled and manager.inspect(restored.name)["sha256"] != source_hash


def test_revision_rejects_stale_source_and_unreviewed_package(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "empty"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    manager = SkillsManager(workspace)
    source = manager.create_draft("notes-v1", "Notes", "Read a note.", lambda _: True)
    digest = manager.inspect(source.name)["sha256"]
    marker = workspace / ".omnix" / "skills" / source.name / "SKILL.md"
    marker.write_text(marker.read_text() + "Changed\n")
    with pytest.raises(PermissionError, match="source changed"):
        manager.stage_revision(source.name, digest, "notes-v2", "Notes", "Read a note.", lambda _: pytest.fail("stale revision requested approval"))
    fresh = manager.inspect(source.name)["sha256"]
    (marker.parent / "script.py").write_text("print('untrusted')\n")
    with pytest.raises(PermissionError, match="source changed"):
        manager.stage_revision(source.name, fresh, "notes-v2", "Notes", "Read a note.", lambda _: pytest.fail("package revision requested approval"))
    with pytest.raises(PermissionError, match="only SKILL.md"):
        manager.stage_revision(source.name, manager.inspect(source.name)["sha256"], "notes-v2", "Notes", "Read a note.", lambda _: pytest.fail("package revision requested approval"))
    assert not (workspace / ".omnix" / "skills" / "notes-v2").exists()


def test_revision_rechecks_source_after_owner_approval(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "empty"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    manager = SkillsManager(workspace)
    manager.create_draft("notes-v1", "Notes", "Read a note.", lambda _: True)
    digest = manager.inspect("notes-v1")["sha256"]
    marker = workspace / ".omnix" / "skills" / "notes-v1" / "SKILL.md"

    def change_during_approval(_: str) -> bool:
        marker.write_text(marker.read_text() + "Changed after review\n")
        return True

    with pytest.raises(PermissionError, match="source changed"):
        manager.stage_revision("notes-v1", digest, "notes-v2", "Notes", "Read a note.", change_during_approval)
    assert not (workspace / ".omnix" / "skills" / "notes-v2").exists()


@pytest.mark.parametrize("name", ["../escape", "UPPER", "a/b", "", "a--b"])
def test_invalid_draft_name_never_requests_approval(tmp_path, monkeypatch, name):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "empty"))
    manager = SkillsManager(tmp_path)
    with pytest.raises(ValueError):
        manager.create_draft(name, "Description", "Instruction", lambda _: pytest.fail("approval requested"))


def test_redirected_skill_parent_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "empty"))
    workspace, outside = tmp_path / "workspace", tmp_path / "outside"
    workspace.mkdir(); outside.mkdir()
    try:
        (workspace / ".omnix").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlink unavailable")
    with pytest.raises(PermissionError):
        SkillsManager(workspace).create_draft("draft", "Description", "Instruction", lambda _: True)
    assert not (outside / "skills").exists()


def test_authenticated_draft_endpoint_creates_disabled_skill(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "empty"))
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-token")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.skills = SkillsManager(workspace)
    server.approvals = SimpleNamespace(request=lambda _: True)
    server.skill_payload = DesktopServer.skill_payload
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/skills/draft"
    data = json.dumps({"name": "note-helper", "description": "Help with notes", "instructions": "Read a selected note."}).encode()
    headers = {"Authorization": "Bearer synthetic-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=5) as response:
            result = json.load(response)["skill"]
        assert result["name"] == "note-helper" and result["enabled"] is False
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_authenticated_revision_endpoint_keeps_original_and_requires_current_digest(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "empty"))
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-revision-token")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    manager = SkillsManager(workspace)
    manager.create_draft("original", "Notes", "Read a note.", lambda _: True)
    digest = manager.inspect("original")["sha256"]
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.skills = manager
    server.approvals = SimpleNamespace(request=lambda _: True)
    server.skill_payload = DesktopServer.skill_payload
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/skills/draft-revision"
    payload = {"source_name": "original", "source_sha256": digest, "name": "updated", "description": "Notes", "instructions": "Read a note and cite it."}
    headers = {"Authorization": "Bearer synthetic-revision-token", "Origin": "tauri://localhost", "Content-Type": "application/json"}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers), timeout=5) as response:
            result = json.load(response)
        assert result["skill"]["name"] == "updated" and result["skill"]["enabled"] is False
        assert result["source_sha256"] == digest
        assert manager.inspect("original")["sha256"] == digest
        payload.update(name="stale", source_sha256="0" * 64)
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers), timeout=5)
        assert denied.value.code == 400
        assert not (workspace / ".omnix" / "skills" / "stale").exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_completed_workflow_stages_review_only_skill_candidate(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-skill-candidate-token")
    store = Store(tmp_path / "candidate.sqlite3")
    service = TaskService(Settings(), store=store)
    definition = {"nodes": [{"id": "read", "action": "agent", "payload": {"prompt": "Read the selected local fixture and report evidence."}, "depends_on": []},
                            {"id": "tidy", "action": "text", "payload": {"operation": "trim", "source_step": "read"}, "depends_on": ["read"]}]}
    workflow_id = store.save_workflow("Fixture review", definition)
    with pytest.raises(ValueError, match="three consecutive"):
        service.skill_draft_from_workflow(workflow_id)
    for _ in range(3):
        run_id = _start_bound_workflow_run(store, workflow_id)
        assert store.finish_workflow_run(run_id, "completed", {"read": "private synthetic result"})
    preview = service.skill_draft_from_workflow(workflow_id)
    assert preview["completed_runs"] == 3 and "Read the selected local fixture" in preview["instructions"]
    assert preview["duration_samples"] == 3 and preview["average_duration_seconds"] >= 0
    assert len(preview["source_outcome_sha256"]) == 64
    assert "private synthetic result" not in json.dumps(preview)
    assert "approval" in preview["disclosure"] and not (tmp_path / ".omnix").exists()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = service
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/workflows/{workflow_id}/skill-draft"
    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(url, timeout=3)
        assert denied.value.code == 401
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Authorization": "Bearer synthetic-skill-candidate-token", "Origin": "tauri://localhost"}), timeout=3) as response:
            assert json.load(response)["draft"]["source_workflow_sha256"] == preview["source_workflow_sha256"]
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=3)

    store.save_workflow("Fixture review", definition, workflow_id)
    with pytest.raises(ValueError, match="three consecutive"):
        service.skill_draft_from_workflow(workflow_id)
    unsafe = {"nodes": [{"id": "delegate", "action": "external_agent", "payload": {}, "depends_on": []}]}
    store.save_workflow("Unsafe", unsafe, workflow_id)
    for _ in range(3):
        run_id = _start_bound_workflow_run(store, workflow_id)
        assert store.finish_workflow_run(run_id, "completed", {})
    with pytest.raises(ValueError, match="native agent or text"):
        service.skill_draft_from_workflow(workflow_id)
    service.close(); store.db.close()


def test_workflow_skill_creation_rechecks_exact_source_after_owner_approval(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "empty"))
    store = Store(tmp_path / "workflow-source-check.sqlite3")
    service = TaskService(Settings(), store=store)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    manager = SkillsManager(workspace)
    definition = {"nodes": [{"id": "review", "action": "agent",
                             "payload": {"prompt": "Review the selected local fixture."}, "depends_on": []}]}
    workflow_id = store.save_workflow("Local review", definition)
    try:
        for _ in range(3):
            run_id = _start_bound_workflow_run(store, workflow_id)
            assert store.finish_workflow_run(run_id, "completed", {"review": "private synthetic result"})
        candidate = service.skill_draft_from_workflow(workflow_id)

        def check_source(draft):
            return lambda: service.verify_workflow_skill_candidate(
                workflow_id, draft["source_workflow_sha256"], draft["source_outcome_sha256"], draft["name"],
                draft["description"], draft["instructions"])

        check_source(candidate)()
        with pytest.raises(ValueError, match="workflow candidate changed"):
            service.verify_workflow_skill_candidate(workflow_id, candidate["source_workflow_sha256"], candidate["source_outcome_sha256"],
                candidate["name"], candidate["description"], candidate["instructions"] + "\nUnreviewed edit")
        with pytest.raises(ValueError, match="source digest is invalid"):
            service.verify_workflow_skill_candidate(workflow_id, "0", candidate["source_outcome_sha256"], candidate["name"],
                candidate["description"], candidate["instructions"])

        approvals = []
        def change_source_after_approval(action):
            approvals.append(action)
            store.save_workflow("Renamed local review", definition, workflow_id)
            return True

        with pytest.raises(ValueError, match="three consecutive"):
            manager.create_draft(candidate["name"], candidate["description"], candidate["instructions"],
                                 change_source_after_approval, source_check=check_source(candidate))
        assert len(approvals) == 1 and manager.browse() == []
        for _ in range(3):
            run_id = _start_bound_workflow_run(store, workflow_id)
            assert store.finish_workflow_run(run_id, "completed", {"review": "private new synthetic result"})
        with pytest.raises(ValueError, match="workflow candidate changed"):
            check_source(candidate)()
        fresh = service.skill_draft_from_workflow(workflow_id)
        assert fresh["source_workflow_sha256"] == candidate["source_workflow_sha256"]
        assert fresh["name"] != candidate["name"]
        def replace_successful_outcome(_action):
            run_id = _start_bound_workflow_run(store, workflow_id)
            assert store.finish_workflow_run(run_id, "completed", {"review": "private replacement result"})
            return True

        with pytest.raises(ValueError, match="workflow candidate changed"):
            manager.create_draft(fresh["name"], fresh["description"], fresh["instructions"],
                                 replace_successful_outcome, source_check=check_source(fresh))
        assert manager.browse() == []
        replaced = service.skill_draft_from_workflow(workflow_id)
        assert replaced["source_workflow_sha256"] == fresh["source_workflow_sha256"]
        assert replaced["instructions"] == fresh["instructions"]
        assert replaced["source_outcome_sha256"] != fresh["source_outcome_sha256"]
        fresh = replaced
        created = manager.create_draft(fresh["name"], fresh["description"], fresh["instructions"],
                                       lambda _action: True, source_check=check_source(fresh))
        assert created.installed and not created.enabled
        assert "private synthetic" not in fresh["instructions"]
    finally:
        service.close()
        store.db.close()


def test_authenticated_workflow_skill_draft_requires_exact_source_and_stays_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-workflow-skill-token")
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "empty"))
    store = Store(tmp_path / "workflow-draft-api.sqlite3")
    service = TaskService(Settings(), store=store)
    definition = {"nodes": [{"id": "review", "action": "agent",
                             "payload": {"prompt": "Review the selected local fixture."}, "depends_on": []}]}
    workflow_id = store.save_workflow("Saved local review", definition)
    for _ in range(3):
        run_id = _start_bound_workflow_run(store, workflow_id)
        assert store.finish_workflow_run(run_id, "completed", {"review": "private synthetic result"})
    candidate = service.skill_draft_from_workflow(workflow_id)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    manager = SkillsManager(workspace)
    approvals = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = service
    server.skills = manager
    server.approvals = SimpleNamespace(request=lambda action: approvals.append(action) or True)
    server.skill_payload = DesktopServer.skill_payload
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/skills/draft"
    headers = {"Authorization": "Bearer synthetic-workflow-skill-token", "Origin": "tauri://localhost",
               "Content-Type": "application/json"}
    payload = {"name": candidate["name"], "description": candidate["description"],
               "instructions": candidate["instructions"],
               "source_workflow": {"workflow_id": workflow_id, "sha256": candidate["source_workflow_sha256"],
                                   "outcome_sha256": candidate["source_outcome_sha256"]}}

    def send(body, *, authenticated=True):
        request = urllib.request.Request(url, data=json.dumps(body).encode(),
            headers=headers if authenticated else {"Origin": "tauri://localhost", "Content-Type": "application/json"},
            method="POST")
        return urllib.request.urlopen(request, timeout=5)

    try:
        with pytest.raises(urllib.error.HTTPError) as denied:
            send(payload, authenticated=False)
        assert denied.value.code == 401
        denied.value.close()
        for invalid in ({**payload, "instructions": candidate["instructions"] + "\nUnreviewed edit"},
                        {**payload, "source_workflow": {"workflow_id": workflow_id, "sha256": "0" * 64}},
                        {**payload, "source_workforce": {"workforce_id": "unrelated"}}):
            with pytest.raises(urllib.error.HTTPError) as rejected:
                send(invalid)
            assert rejected.value.code == 400
            rejected.value.close()
        assert approvals == [] and manager.browse() == []

        def change_during_approval(action):
            approvals.append(action)
            store.save_workflow("Renamed local review", definition, workflow_id)
            return True

        server.approvals.request = change_during_approval
        with pytest.raises(urllib.error.HTTPError) as stale:
            send(payload)
        assert stale.value.code == 400
        stale.value.close()
        assert len(approvals) == 1 and manager.browse() == []
        for _ in range(3):
            run_id = _start_bound_workflow_run(store, workflow_id)
            assert store.finish_workflow_run(run_id, "completed", {"review": "private new result"})
        fresh = service.skill_draft_from_workflow(workflow_id)
        payload.update(name=fresh["name"], description=fresh["description"], instructions=fresh["instructions"],
                       source_workflow={"workflow_id": workflow_id, "sha256": fresh["source_workflow_sha256"],
                                        "outcome_sha256": fresh["source_outcome_sha256"]})
        server.approvals.request = lambda action: approvals.append(action) or True
        with send(payload) as response:
            result = json.load(response)
            created = result["skill"]
        assert result["provenance_recorded"] is True
        from omnix.skill_candidate_provenance import workflow_candidate_history
        provenance = workflow_candidate_history(store, created["name"])
        assert provenance["workflow_id"] == workflow_id
        assert provenance["definition_sha256"] == fresh["source_workflow_sha256"]
        with urllib.request.urlopen(urllib.request.Request(url.replace("/skills/draft", f"/skills/{created['name']}/inspect"), headers=headers), timeout=5) as response:
            inspected = json.load(response)
            assert inspected["workflow_provenance"] == provenance
            assert inspected["workflow_source_status"] == "current"
        run_id = _start_bound_workflow_run(store, workflow_id)
        assert store.finish_workflow_run(run_id, "completed", {})
        with urllib.request.urlopen(urllib.request.Request(url.replace("/skills/draft", f"/skills/{created['name']}/inspect"), headers=headers), timeout=5) as response:
            assert json.load(response)["workflow_source_status"] == "changed"
        assert created["name"] == fresh["name"] and created["installed"] is True and created["enabled"] is False
        assert workflow_id in approvals[-1] and fresh["source_workflow_sha256"] in approvals[-1]
        assert "private new result" not in json.dumps(created)
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=5)
        service.close(); store.db.close()


@pytest.mark.parametrize("nodes, error", [
    ([{"id": "one", "action": "agent", "payload": {"prompt": "First"}, "depends_on": []},
      {"id": "two", "action": "agent", "payload": {"prompt": "Second"}, "depends_on": []}], "parallel"),
    ([{"id": "one", "action": "agent", "payload": {"prompt": "First", "tools": ["shell"]}, "depends_on": []}], "agent settings"),
    ([{"id": "one", "action": "agent", "payload": {"prompt": "First"}, "depends_on": [], "retries": 1}], "hidden retries"),
    ([{"id": "one", "action": "text", "payload": {"operation": "trim", "text": "Private fixture"}, "depends_on": []}], "text transform"),
])
def test_skill_candidate_refuses_procedures_it_cannot_faithfully_represent(tmp_path, nodes, error):
    store = Store(tmp_path / "skill-candidate-boundary.sqlite3")
    service = TaskService(Settings(), store=store)
    try:
        workflow_id = store.save_workflow("Bounded fixture", {"nodes": nodes})
        for _ in range(3):
            run_id = _start_bound_workflow_run(store, workflow_id)
            assert store.finish_workflow_run(run_id, "completed", {})
        with pytest.raises(ValueError, match=error):
            service.skill_draft_from_workflow(workflow_id)
    finally:
        service.close(); store.db.close()


def test_saved_workforce_outcomes_stage_only_reviewable_disabled_skill(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "workforce-skill-fixture-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "empty"))
    store = Store(tmp_path / "workforce-skill.sqlite3")
    service = TaskService(Settings(), store=store)
    team_id = service.save_workforce("Local review team", [{"role": "Reviewer",
        "prompt": "Summarise only the selected local evidence and state uncertainty.",
        "model": None, "allowed_tools": []}], "")
    team = next(item for item in store.workforce() if item["id"] == team_id)
    agent_id = team["tasks"][0]["agent_id"]
    parent = store.create_job("synthetic parent")

    def outcome(state="completed"):
        prompt = ("Goal milestone:\nprivate synthetic task prompt\n\nSpecialist role: Reviewer\n"
                  "Saved specialist instructions:\n" + team["tasks"][0]["prompt"])
        child = store.create_job(prompt, parent_job_id=parent,
            policy={"workforce_id": team_id, "workforce_revision": team["revision"],
                    "agent_id": agent_id}, delegation_role="Reviewer")
        assert store.finish_job(child, state, result="private synthetic result")
        return child

    try:
        with pytest.raises(ValueError, match="three consecutive"):
            service.skill_draft_from_workforce(team_id, agent_id, team["revision"])
        for _ in range(3):
            outcome()
        draft = service.skill_draft_from_workforce(team_id, agent_id, team["revision"])
        assert draft["completed_runs"] == 3 and draft["rated_runs"] == 0
        assert draft["positive_ratings"] == 0
        assert draft["source_workforce_revision"] == team["revision"]
        assert team["tasks"][0]["prompt"] in draft["instructions"]
        assert "private synthetic task prompt" not in json.dumps(draft)
        assert "private synthetic result" not in json.dumps(draft)
        assert "not independent verification" in draft["disclosure"]
        assert "separate approvals" in draft["disclosure"]
        unattributed = store.create_job("unattributed synthetic child", parent_job_id=parent,
            policy={"workforce_id": team_id, "workforce_revision": team["revision"],
                    "agent_id": agent_id})
        assert store.finish_job(unattributed, "completed", result="private unattributed result")
        assert service.skill_draft_from_workforce(team_id, agent_id, team["revision"]) == draft

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.tasks = service
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}/v1/workforce/skill-draft"
        body = json.dumps({"workforce_id": team_id, "agent_id": agent_id,
                           "revision": team["revision"]}).encode()
        headers = {"Authorization": "Bearer workforce-skill-fixture-token",
                   "Origin": "tauri://localhost", "Content-Type": "application/json"}
        try:
            with pytest.raises(urllib.error.HTTPError) as denied:
                urllib.request.urlopen(urllib.request.Request(url, data=body, method="POST"), timeout=3)
            assert denied.value.code == 401
            with pytest.raises(urllib.error.HTTPError) as malformed:
                urllib.request.urlopen(urllib.request.Request(url, data=json.dumps({
                    "workforce_id": team_id, "agent_id": agent_id, "revision": team["revision"],
                    "enable": True}).encode(), headers=headers, method="POST"), timeout=3)
            assert malformed.value.code == 400
            with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers,
                                                                method="POST"), timeout=3) as response:
                assert json.load(response)["draft"] == draft
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=3)

        workspace = tmp_path / "workspace"
        workspace.mkdir()
        manager = SkillsManager(workspace)
        assert manager.browse() == []
        created = manager.create_draft(draft["name"], draft["description"], draft["instructions"],
                                       lambda _action: True)
        assert created.installed and not created.enabled
        assert manager.relevant_context(draft["name"])[1] == []

        rejected = outcome("failed")
        with pytest.raises(ValueError, match="three consecutive"):
            service.skill_draft_from_workforce(team_id, agent_id, team["revision"])
        for _ in range(3):
            outcome()
        low = store.evaluate_task_learning(store.db.execute(
            "SELECT id FROM jobs WHERE parent_job_id=? ORDER BY created DESC,id DESC LIMIT 1", (parent,)).fetchone()[0], 1)
        assert low["rating"] == 1
        with pytest.raises(ValueError, match="owner ratings"):
            service.skill_draft_from_workforce(team_id, agent_id, team["revision"])

        current = next(item for item in store.workforce() if item["id"] == team_id)
        service.update_workforce(team_id, current["name"], current["tasks"], "Changed context",
                                 current["revision"])
        with pytest.raises(ValueError, match="revision changed"):
            service.skill_draft_from_workforce(team_id, agent_id, team["revision"])
        assert store.job(rejected)["state"] == "failed"
    finally:
        service.close(); store.db.close()


def test_sourced_skill_creation_rechecks_workforce_after_approval_before_write(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-sourced-draft-token")
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "empty"))
    store = Store(tmp_path / "sourced-draft.sqlite3")
    service = TaskService(Settings(), store=store)
    team_id = service.save_workforce("Local reviewer", [{"role": "Reviewer", "prompt": "Summarise local evidence only.",
        "model": None, "allowed_tools": []}], "")
    team = next(item for item in store.workforce() if item["id"] == team_id)
    agent_id = team["tasks"][0]["agent_id"]

    def outcome(state="completed"):
        parent = store.create_job("synthetic parent")
        prompt = ("Goal milestone:\nprivate synthetic task\n\nSpecialist role: Reviewer\n"
                  "Saved specialist instructions:\n" + team["tasks"][0]["prompt"])
        child = store.create_job(prompt, parent_job_id=parent,
            policy={"workforce_id": team_id, "workforce_revision": team["revision"], "agent_id": agent_id},
            delegation_role="Reviewer")
        assert store.finish_job(child, state, result="private result" if state == "completed" else None,
                                error="synthetic failure" if state == "failed" else None)
        return child

    for _ in range(3):
        outcome()
    candidate = service.skill_draft_from_workforce(team_id, agent_id, team["revision"])
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    manager = SkillsManager(workspace)
    approved_actions: list[str] = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tasks = service
    server.skills = manager
    server.approvals = SimpleNamespace(request=lambda action: approved_actions.append(action) or True)
    server.skill_payload = DesktopServer.skill_payload
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/skills/draft"
    headers = {"Authorization": "Bearer synthetic-sourced-draft-token", "Origin": "tauri://localhost",
               "Content-Type": "application/json"}
    source = {"workforce_id": team_id, "agent_id": agent_id, "revision": team["revision"],
              "outcome_sha256": candidate["source_outcome_sha256"]}

    def submit(name: str, candidate_source=source, *, description=None, instructions=None):
        body = {"name": name, "description": candidate["description"] if description is None else description,
                "instructions": candidate["instructions"] if instructions is None else instructions,
                "source_workforce": candidate_source}
        return urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers,
                                                              method="POST"), timeout=5)

    try:
        for field, changed in (("description", "Unrelated procedure"), ("instructions", "Use different instructions.")):
            with pytest.raises(urllib.error.HTTPError) as unrelated:
                submit(f"reviewer-unrelated-{field}", **{field: changed})
            assert unrelated.value.code == 400
            assert not (workspace / ".omnix" / "skills" / f"reviewer-unrelated-{field}").exists()
        assert approved_actions == []
        with submit("reviewer-sourced-one") as response:
            created = json.load(response)["skill"]
        assert created["name"] == "reviewer-sourced-one" and created["enabled"] is False
        assert len(approved_actions) == 1
        assert all(value in approved_actions[0] for value in (team_id, agent_id, team["revision"], "SHA-256"))
        assert "private synthetic task" not in approved_actions[0]
        assert "private result" not in approved_actions[0]

        outcome("failed")
        with pytest.raises(urllib.error.HTTPError) as stale_before_approval:
            submit("reviewer-sourced-stale")
        assert stale_before_approval.value.code == 400
        assert len(approved_actions) == 1
        assert not (workspace / ".omnix" / "skills" / "reviewer-sourced-stale").exists()

        for _ in range(3):
            outcome()
        source["outcome_sha256"] = service.skill_draft_from_workforce(team_id, agent_id, team["revision"])["source_outcome_sha256"]
        def replace_successful_outcome(action: str) -> bool:
            approved_actions.append(action)
            outcome()
            return True
        server.approvals = SimpleNamespace(request=replace_successful_outcome)
        with pytest.raises(urllib.error.HTTPError) as stale_successful_run:
            submit("reviewer-sourced-new-success")
        assert stale_successful_run.value.code == 400
        assert not (workspace / ".omnix" / "skills" / "reviewer-sourced-new-success").exists()
        assert len(approved_actions) == 2
        refreshed = service.skill_draft_from_workforce(team_id, agent_id, team["revision"])
        assert refreshed["instructions"] == candidate["instructions"]
        assert refreshed["source_outcome_sha256"] != source["outcome_sha256"]
        source["outcome_sha256"] = refreshed["source_outcome_sha256"]
        def change_during_approval(action: str) -> bool:
            approved_actions.append(action)
            outcome("failed")
            return True
        server.approvals = SimpleNamespace(request=change_during_approval)
        with pytest.raises(urllib.error.HTTPError) as stale_after_approval:
            submit("reviewer-sourced-raced")
        assert stale_after_approval.value.code == 400
        assert len(approved_actions) == 3
        assert not (workspace / ".omnix" / "skills" / "reviewer-sourced-raced").exists()
        with pytest.raises(urllib.error.HTTPError) as malformed:
            submit("reviewer-sourced-malformed", {**source, "enable": True})
        assert malformed.value.code == 400
        assert not (workspace / ".omnix" / "skills" / "reviewer-sourced-malformed").exists()
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=5)
        service.close(); store.db.close()


def test_workforce_skill_candidate_rejects_tool_scope_and_sensitive_instruction(tmp_path):
    store = Store(tmp_path / "workforce-skill-boundary.sqlite3")
    service = TaskService(Settings(), store=store)
    try:
        tool_team = service.save_workforce("Tool team", [{"role": "Reader", "prompt": "Review the local file.",
            "model": None, "allowed_tools": ["read_file"]}], "")
        saved = next(item for item in store.workforce() if item["id"] == tool_team)
        with pytest.raises(ValueError, match="no tool"):
            service.skill_draft_from_workforce(tool_team, saved["tasks"][0]["agent_id"], saved["revision"])
        sensitive_team = service.save_workforce("Sensitive team", [{"role": "Reviewer",
            "prompt": "Contact owner@example.test for details.", "model": None, "allowed_tools": []}], "")
        saved = next(item for item in store.workforce() if item["id"] == sensitive_team)
        with pytest.raises(ValueError, match="sensitive"):
            service.skill_draft_from_workforce(sensitive_team, saved["tasks"][0]["agent_id"], saved["revision"])
    finally:
        service.close(); store.db.close()


def _start_bound_workflow_run(store, workflow_id):
    from omnix.workflow_proactive import workflow_revision
    row = store.db.execute("SELECT definition_json FROM workflows WHERE id=?", (workflow_id,)).fetchone()
    run_id = store.start_workflow_run(workflow_id)
    store.bind_workflow_run_revision(run_id, workflow_id, workflow_revision(json.loads(row["definition_json"])))
    return run_id


def test_workflow_skill_requires_exact_recorded_run_bindings(tmp_path):
    store = Store(tmp_path / "bound-skill.sqlite3")
    try:
        definition = {"nodes": [{"id": "review", "action": "agent", "payload": {"prompt": "Review fixture"}, "depends_on": []}]}
        workflow_id = store.save_workflow("Review", definition)
        for _ in range(3):
            run_id = store.start_workflow_run(workflow_id)
            assert store.finish_workflow_run(run_id, "completed", {})
        with pytest.raises(ValueError, match="bound to the current workflow revision"):
            store.workflow_skill_candidate(workflow_id)
        for _ in range(3):
            run_id = _start_bound_workflow_run(store, workflow_id)
            assert store.finish_workflow_run(run_id, "completed", {})
        candidate = store.workflow_skill_candidate(workflow_id)
        assert candidate["completed_runs"] == 3
        with store.db:
            store.db.execute("UPDATE events SET detail='{}' WHERE task_id=? AND kind='workflow_run_revision_bound'", (run_id,))
        with pytest.raises(ValueError, match="bound to the current workflow revision"):
            store.workflow_skill_candidate(workflow_id)
    finally:
        store.db.close()
