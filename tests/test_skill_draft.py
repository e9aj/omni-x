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
        run_id = store.start_workflow_run(workflow_id)
        assert store.finish_workflow_run(run_id, "completed", {"read": "private synthetic result"})
    preview = service.skill_draft_from_workflow(workflow_id)
    assert preview["completed_runs"] == 3 and "Read the selected local fixture" in preview["instructions"]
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
        run_id = store.start_workflow_run(workflow_id)
        assert store.finish_workflow_run(run_id, "completed", {})
    with pytest.raises(ValueError, match="native agent or text"):
        service.skill_draft_from_workflow(workflow_id)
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
            run_id = store.start_workflow_run(workflow_id)
            assert store.finish_workflow_run(run_id, "completed", {})
        with pytest.raises(ValueError, match=error):
            service.skill_draft_from_workflow(workflow_id)
    finally:
        service.close(); store.db.close()
