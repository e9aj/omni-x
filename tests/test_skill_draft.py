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
