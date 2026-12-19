import hashlib
import json

import pytest

from omnix.skills_manager import SkillsManager


def test_reviewed_instruction_snapshot_roundtrips_to_separate_disabled_draft(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "empty"))
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    source = SkillsManager(first)
    source.create_draft("notes-review", "Review notes", "Read the selected note.", lambda _: True)
    snapshot = source.inspect("notes-review")
    file = snapshot["manifest"]["files"][0]
    assert file["path"] == "SKILL.md"
    assert file["sha256"] == hashlib.sha256(snapshot["content"].encode()).hexdigest()
    canonical = json.dumps(snapshot["manifest"], ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    assert snapshot["sha256"] == hashlib.sha256(canonical.encode()).hexdigest()
    assert snapshot["external_skill_references"] == []
    target = SkillsManager(second)
    with pytest.raises(PermissionError):
        target.create_draft("notes-review", "Review notes", "Read the selected note.", lambda _: False)
    assert not (second / ".omnix").exists()
    record = target.create_draft("notes-review", "Review notes", "Read the selected note.", lambda _: True)
    assert not record.enabled and target.active() == []
    assert target.inspect(record.name)["content"] == snapshot["content"]
    assert source.inspect(record.name)["sha256"] == snapshot["sha256"]
