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


def test_skill_package_manifest_invalidates_on_added_modified_and_removed_files(tmp_path: Path):
    package = tmp_path / ".omnix" / "skills" / "review"
    package.mkdir(parents=True)
    (package / "SKILL.md").write_text("description: Review\nInstructions", encoding="utf-8")
    resource = package / "scripts" / "check.py"
    resource.parent.mkdir()
    resource.write_text("print('first')", encoding="utf-8")
    manager = SkillsManager(tmp_path)
    review = manager.inspect("review")
    assert next(item for item in review["previews"] if item["path"] == "scripts/check.py")["content"] == "print('first')"
    assert {item["path"] for item in review["manifest"]["files"]} == {"SKILL.md", "scripts", "scripts/check.py"}
    manager.set_enabled("review", True, review["sha256"])
    resource.write_text("print('changed')", encoding="utf-8")
    assert not manager.browse()[0].enabled and manager.active() == []
    with pytest.raises(PermissionError):
        manager.set_enabled("review", True, review["sha256"])
    manager.set_enabled("review", True, manager.inspect("review")["sha256"])
    extra = package / "new.dat"
    extra.write_bytes(b"\x00binary")
    assert not manager.browse()[0].enabled
    review = manager.inspect("review")
    assert all(item["path"] != "new.dat" for item in review["previews"])
    manager.set_enabled("review", True, review["sha256"])
    resource.unlink()
    assert not manager.browse()[0].enabled


def test_skill_package_rejects_hard_links_and_excess_content(tmp_path: Path):
    import os
    package = tmp_path / ".omnix" / "skills" / "review"
    package.mkdir(parents=True)
    (package / "SKILL.md").write_text("description: Review", encoding="utf-8")
    manager = SkillsManager(tmp_path)
    manager.set_enabled("review", True, manager.inspect("review")["sha256"])
    target = package / "oversized.dat"
    target.write_bytes(b"x" * 2_000_001)
    assert manager.browse() == [] and manager.active() == []
    target.unlink()
    outside = tmp_path / "external.txt"
    outside.write_text("external", encoding="utf-8")
    try:
        os.link(outside, package / "hard-link.txt")
    except OSError:
        pytest.skip("hard links unavailable")
    assert manager.browse() == [] and manager.active() == []


def test_skill_package_rejects_symlinked_resource(tmp_path: Path):
    package = tmp_path / ".omnix" / "skills" / "review"
    package.mkdir(parents=True)
    (package / "SKILL.md").write_text("description: Review", encoding="utf-8")
    target = tmp_path / "external.txt"
    target.write_text("external", encoding="utf-8")
    try:
        (package / "link.txt").symlink_to(target)
    except OSError:
        pytest.skip("symlinks unavailable")
    assert SkillsManager(tmp_path).browse() == []


def test_skill_package_rejects_windows_opened_handle_outside_root(tmp_path: Path, monkeypatch):
    import os
    from omnix.skills_manager import _package_snapshot
    if os.name != "nt":
        pytest.skip("Windows handle verification")
    package = tmp_path / "package"
    package.mkdir()
    marker = package / "SKILL.md"
    marker.write_text("description: Review", encoding="utf-8")
    monkeypatch.setattr("omnix.skills_manager._windows_final_path", lambda _: tmp_path / "outside" / "SKILL.md")
    with pytest.raises(ValueError, match="outside"):
        _package_snapshot(marker)


def test_skill_package_rejects_root_replaced_during_enumeration(tmp_path: Path, monkeypatch):
    import os
    from omnix.skills_manager import _package_snapshot
    package = tmp_path / "package"
    package.mkdir()
    (package / "SKILL.md").write_text("original", encoding="utf-8")
    replacement = tmp_path / "replacement"
    replacement.mkdir()
    (replacement / "SKILL.md").write_text("replacement", encoding="utf-8")
    original_scandir = os.scandir
    swapped = False

    def replace_before_scan(path):
        nonlocal swapped
        if not swapped and Path(path) == package:
            swapped = True
            package.rename(tmp_path / "original")
            replacement.rename(package)
        return original_scandir(path)

    monkeypatch.setattr("omnix.skills_manager.os.scandir", replace_before_scan)
    with pytest.raises(ValueError, match="root changed"):
        _package_snapshot(package / "SKILL.md")
    assert swapped


def test_skill_declared_dependencies_cannot_be_enabled_without_integrity_verification(tmp_path: Path):
    package = tmp_path / ".omnix" / "skills" / "review"
    package.mkdir(parents=True)
    marker = package / "SKILL.md"
    marker.write_text("description: Review\nInstructions", encoding="utf-8")
    manager = SkillsManager(tmp_path)
    manager.set_enabled("review", True, manager.inspect("review")["sha256"])
    saved = manager.state_path.read_text(encoding="utf-8")
    marker.write_text("description: Review\ndependencies: interpreter\nInstructions", encoding="utf-8")
    review = manager.inspect("review")
    assert not manager.browse()[0].enabled
    with pytest.raises(PermissionError, match="dependencies"):
        manager.validate_enable("review", review["sha256"])
    with pytest.raises(PermissionError, match="dependencies"):
        manager.set_enabled("review", True, review["sha256"])
    assert manager.active() == []
    assert manager.state_path.read_text(encoding="utf-8") == saved


@pytest.mark.parametrize("link", [
    "[Other skill](../other/SKILL.md)",
    "[Remote skill](https://example.invalid/skills/other/SKILL.md)",
    "[Remote skill](https://example.invalid/other/SKILL.md)",
])
def test_skill_links_to_separate_skill_cannot_be_enabled_or_loaded(tmp_path: Path, link: str):
    package = tmp_path / ".omnix" / "skills" / "review"
    package.mkdir(parents=True)
    (package / "SKILL.md").write_text(f"description: Review\n\n{link}\n", encoding="utf-8")
    manager = SkillsManager(tmp_path)
    review = manager.inspect("review")
    assert review["external_skill_references"] == [link.split("](", 1)[1].rstrip(")")]
    with pytest.raises(PermissionError, match="separate skill"):
        manager.set_enabled("review", True, review["sha256"])
    assert manager.active() == []
    assert manager.relevant_context("review")[1] == []


def test_in_package_reference_is_covered_by_immutable_package_manifest(tmp_path: Path):
    package = tmp_path / ".omnix" / "skills" / "review"
    (package / "references").mkdir(parents=True)
    (package / "SKILL.md").write_text("description: Review\n\n[Guide](references/guide.md)\n", encoding="utf-8")
    (package / "references" / "guide.md").write_text("Reviewed guide", encoding="utf-8")
    manager = SkillsManager(tmp_path)
    review = manager.inspect("review")
    assert review["external_skill_references"] == []
    assert {item["path"] for item in review["manifest"]["files"]} == {"SKILL.md", "references", "references/guide.md"}
    assert manager.set_enabled("review", True, review["sha256"]).enabled


@pytest.mark.parametrize("link", [
    "[Other skill]: https://example.invalid/skills/other/SKILL.md",
    '<a href="https://example.invalid/skills/other/SKILL.md">Other skill</a>',
])
def test_skill_reference_and_html_links_cannot_hide_external_skill_dependencies(tmp_path: Path, link: str):
    package = tmp_path / ".omnix" / "skills" / "review"
    package.mkdir(parents=True)
    (package / "SKILL.md").write_text(f"description: Review\n\n{link}\n", encoding="utf-8")
    manager = SkillsManager(tmp_path)
    review = manager.inspect("review")
    assert review["external_skill_references"] == ["https://example.invalid/skills/other/SKILL.md"]
    with pytest.raises(PermissionError, match="separate skill"):
        manager.set_enabled("review", True, review["sha256"])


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
