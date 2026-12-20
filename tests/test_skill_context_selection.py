from omnix import skills_manager


def test_context_hashes_only_relevant_packages_and_rechecks_changes(tmp_path, monkeypatch):
    root = tmp_path / "skills"
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "empty"))
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    for name in ("database-review", "frontend-layout", "database-backup"):
        directory = root / name
        directory.mkdir(parents=True)
        (directory / "SKILL.md").write_text(f"description: Synthetic {name}\n\nReview {name}", encoding="utf-8")
    manager = skills_manager.SkillsManager(tmp_path)
    for item in manager.browse():
        snapshot = manager.inspect(item.name)
        manager.set_enabled(item.name, True, snapshot["sha256"])
    original = skills_manager._package_snapshot
    inspected = []

    def count(marker):
        inspected.append(marker.parent.name)
        return original(marker)

    monkeypatch.setattr(skills_manager, "_package_snapshot", count)
    text, names, skipped = manager.relevant_context("database")
    assert set(names) == {"database-review", "database-backup"}
    assert not skipped and "frontend-layout" not in text
    assert "frontend-layout" not in inspected
    assert inspected.count("database-review") >= 2
    (root / "database-review" / "SKILL.md").write_text("changed after approval", encoding="utf-8")
    text, names, _ = manager.relevant_context("database")
    assert "database-review" not in names and "changed after approval" not in text
