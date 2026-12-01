from pathlib import Path

import pytest

from omnix.credentials import CredentialManager
from omnix.skills_manager import SkillsManager


def test_skills_manager_browse_install_enable_and_permissions(tmp_path: Path):
    source = tmp_path / "reviewed-skill"
    source.mkdir()
    (source / "SKILL.md").write_text(
        "description: Review code\npermissions: filesystem.read,terminal.read\ncredentials: GITHUB_TOKEN\n",
        encoding="utf-8",
    )
    manager = SkillsManager(tmp_path / "workspace")
    manager.state_path = tmp_path / "state.json"
    with pytest.raises(PermissionError):
        manager.install(source)
    record = manager.install(source, reviewed=True)
    assert record.installed is True
    assert record.enabled is False
    assert record.credentials == ("GITHUB_TOKEN",)
    enabled = manager.set_enabled(record.name, True, manager.inspect(record.name)["sha256"])
    assert enabled.enabled is True


def test_skill_review_is_bound_to_exact_content_and_legacy_state_is_preserved(tmp_path: Path, monkeypatch):
    import json
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    skill = tmp_path / "workspace" / ".omnix" / "skills" / "review" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("description: Review\npermissions: filesystem.read\nOriginal", encoding="utf-8")
    manager = SkillsManager(tmp_path / "workspace")
    manager.state_path.parent.mkdir(parents=True, exist_ok=True)
    legacy = '{"review": {"enabled": true, "installed": true}}\n'
    manager.state_path.write_text(legacy, encoding="utf-8")
    manager = SkillsManager(tmp_path / "workspace")
    assert not manager.browse()[0].enabled
    assert manager.active() == []
    assert manager.state_path.read_text(encoding="utf-8") == legacy
    first = manager.inspect("review")
    with pytest.raises(PermissionError):
        manager.set_enabled("review", True)
    skill.write_text("description: Review\npermissions: filesystem.read\nChanged", encoding="utf-8")
    with pytest.raises(PermissionError):
        manager.set_enabled("review", True, first["sha256"])
    current = manager.inspect("review")
    manager.set_enabled("review", True, current["sha256"])
    assert manager.active()[0].instructions.endswith("Changed")
    skill.write_text("description: Review\npermissions: filesystem.read\nAltered", encoding="utf-8")
    assert not manager.browse()[0].enabled
    assert manager.active() == []
    assert manager.relevant_context("review", allowed_permissions={"filesystem.read"})[1] == []
    assert json.loads(manager.state_path.read_text(encoding="utf-8"))["review"]["enabled"] is True


def test_skill_disappearing_during_active_load_fails_closed(tmp_path: Path, monkeypatch):
    skill = tmp_path / ".omnix" / "skills" / "review" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("description: Review\nInstructions", encoding="utf-8")
    manager = SkillsManager(tmp_path)
    manager.set_enabled("review", True, manager.inspect("review")["sha256"])
    monkeypatch.setattr(manager, "inspect", lambda _name: (_ for _ in ()).throw(FileNotFoundError()))
    assert manager.active() == []


def test_credential_manager_scopes_and_revokes_without_listing_values(tmp_path: Path, monkeypatch):
    values = {}
    monkeypatch.setattr("omnix.credentials.set_secret", lambda name, value: values.__setitem__(name, value))
    monkeypatch.setattr("omnix.credentials.get_secret", lambda name: values.get(name))
    manager = CredentialManager(tmp_path / "credentials.json")
    manager.put("github", "token", "secret-value")
    assert manager.get("github", "token") == "secret-value"
    assert manager.get("github", "token", allowed_integrations={"stripe"}) is None
    assert all("secret-value" not in item.values() for item in manager.list())
    assert manager.revoke("github", "token") is True
    assert manager.get("github", "token") is None
