import json

import pytest

from omnix.skill_selection_review import review_skill_selection
from omnix.skills_manager import SkillsManager


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "empty"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    result = SkillsManager(workspace)
    result.create_draft("report-review", "Review reports", "Local instructions", lambda _: True)
    return result


def test_explains_matching_and_approval_without_changing_state(manager, monkeypatch):
    disabled = review_skill_selection(manager, "report-review", "Review the report")
    assert disabled["name_matches"] and disabled["blockers"] == ["disabled", "review_required"]
    snapshot = manager.inspect("report-review")
    manager.set_enabled("report-review", True, snapshot["sha256"])
    before = manager.state_path.read_bytes()
    monkeypatch.setattr(manager, "relevant_context", lambda *args, **kwargs: pytest.fail("must not load skills"))
    matched = review_skill_selection(manager, "report-review", "Review the report")
    assert matched["blockers"] == [] and matched["runtime_checks_pending"] is True
    assert matched["package_sha256"] == snapshot["sha256"]
    unmatched = review_skill_selection(manager, "report-review", "Summarise this document")
    assert unmatched["blockers"] == ["no_name_match"]
    assert "Review the report" not in json.dumps(matched)
    assert manager.state_path.read_bytes() == before


def test_changed_package_and_declared_requirements_are_reported(manager):
    snapshot = manager.inspect("report-review")
    manager.set_enabled("report-review", True, snapshot["sha256"])
    path = manager.workspace / ".omnix" / "skills" / "report-review" / "SKILL.md"
    path.write_text("---\nname: report-review\npermissions: filesystem.read\ncredentials: private-key-label\n"
                    "dependencies: unverified-tool\n---\nInstructions\n", encoding="utf-8")
    result = review_skill_selection(manager, "report-review", "report")
    assert result["blockers"] == ["review_required", "unverified_dependencies"]
    assert result["permission_count"] == 1 and result["credential_count"] == 1
    assert "private-key-label" not in json.dumps(result)
    assert "unverified-tool" not in json.dumps(result)
    assert not next(s for s in manager.browse() if s.name == "report-review").enabled


def test_review_identifies_other_enabled_name_matches_without_loading(manager):
    manager.create_draft("report-check", "Check reports", "Check local reports", lambda _: True)
    snapshot = manager.inspect("report-check")
    manager.set_enabled("report-check", True, snapshot["sha256"])
    result = review_skill_selection(manager, "report-review", "Review the report")
    assert result["other_enabled_matches"] == ["report-check"]
    assert result["other_enabled_match_count"] == 1
    assert "Check local reports" not in json.dumps(result)


@pytest.mark.parametrize("name,prompt", [("../other", "report"), ("report-review", ""),
                                        ("report-review", "x" * 4001), ("report-review", "x\0y")])
def test_invalid_review_is_rejected(manager, name, prompt):
    with pytest.raises(ValueError):
        review_skill_selection(manager, name, prompt)
