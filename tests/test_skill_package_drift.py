import json

import pytest

from omnix.skills_manager import SkillsManager
from omnix.skill_package_drift import package_drift


def test_inspection_compares_last_approval_without_enabling_changed_package(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "empty"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    manager = SkillsManager(workspace)
    manager.create_draft("fixture", "Local fixture", "Original instruction", lambda _: True)
    root = workspace / ".omnix" / "skills" / "fixture"
    (root / "removed.txt").write_text("private old content", encoding="utf-8")
    first = manager.inspect("fixture")
    assert first["review_drift"]["status"] == "unavailable"
    manager.set_enabled("fixture", True, first["sha256"])
    assert manager.inspect("fixture")["review_drift"]["status"] == "unchanged"
    (root / "removed.txt").unlink()
    (root / "added.txt").write_text("private new content", encoding="utf-8")
    (root / "SKILL.md").write_text("Changed private instruction", encoding="utf-8")
    current = manager.inspect("fixture")
    drift = current["review_drift"]
    assert drift["status"] == "changed" and drift["previous_sha256"] == first["sha256"]
    assert [(c["path"], c["kind"]) for c in drift["changes"]] == [
        ("SKILL.md", "changed"), ("added.txt", "added"), ("removed.txt", "removed")]
    assert "private" not in json.dumps(drift)
    assert not next(item for item in manager.browse() if item.name == "fixture").enabled
    with pytest.raises(PermissionError):
        manager.set_enabled("fixture", True, first["sha256"])
    assert manager.inspect("fixture")["review_drift"] == drift
    manager.set_enabled("fixture", True, current["sha256"])
    assert manager.inspect("fixture")["review_drift"]["status"] == "unchanged"


def test_corrupt_or_unsafe_previous_manifest_is_unavailable():
    import hashlib

    manifest = {"version": 1, "files": [{"path": "../outside", "type": "directory"}]}
    sha = hashlib.sha256(json.dumps(manifest, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    state = {"reviewed_manifest_version": 1, "reviewed_sha256": sha, "reviewed_manifest": manifest}
    current = {"sha256": "a" * 64, "manifest": {"version": 1, "files": []}}
    assert package_drift(state, current)["status"] == "unavailable"
    assert package_drift(state | {"reviewed_sha256": "b" * 64}, current)["changes"] == []
