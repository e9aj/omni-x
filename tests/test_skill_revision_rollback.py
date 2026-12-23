import json

import pytest

from omnix.skill_revision_history import revision_detail
from omnix.skill_revision_rollback import rollback_skill_revision, skill_rollback_review
from omnix.skills_manager import SkillsManager
from omnix.store import Store


@pytest.fixture
def versions(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = Store(tmp_path / "skill-history.sqlite")
    manager = SkillsManager(workspace)
    manager.create_draft("notes-v1", "Review notes", "Read the selected note.", lambda _: True)
    source = manager.inspect("notes-v1")["sha256"]
    manager.set_enabled("notes-v1", True, source)
    manager.stage_revision("notes-v1", source, "notes-v2", "Review notes", "Review the selected note carefully.", lambda _: True)
    child = manager.inspect("notes-v2")["sha256"]
    store.record_skill_event("notes-v2", "revision-staged", revision_detail("notes-v1", source, child))
    manager.set_enabled("notes-v2", True, child)
    manager.set_enabled("notes-v1", False)
    yield manager, store, source, child
    store.db.close()


def test_rollback_switches_only_exact_previously_reviewed_versions(versions):
    manager, store, source, child = versions
    preview = skill_rollback_review(manager, store, "notes-v2")
    review = preview["review"]
    assert not review["source_enabled"] and review["source_sha256"] == source and review["revision_sha256"] == child
    assert "Read the selected note." in preview["contents"]["notes-v1"]
    approvals = []
    result = rollback_skill_revision(manager, store, "notes-v2", review["review_sha256"], True,
                                     lambda action: approvals.append(action) or True)
    assert result["rolled_back"] and result["history_recorded"]
    assert source in approvals[0] and child in approvals[0]
    assert {skill.name for skill in manager.active()} == {"notes-v1"}
    assert manager.inspect("notes-v1")["sha256"] == source
    assert manager.inspect("notes-v2")["sha256"] == child
    assert json.loads(store.skill_events("notes-v2")[-1]["detail"])["review_sha256"] == review["review_sha256"]
    with pytest.raises(ValueError, match="currently"):
        skill_rollback_review(manager, store, "notes-v2")


def test_rollback_rechecks_after_approval_and_denial_is_inert(versions):
    manager, store, source, child = versions
    digest = skill_rollback_review(manager, store, "notes-v2")["review"]["review_sha256"]
    with pytest.raises(ValueError):
        rollback_skill_revision(manager, store, "notes-v2", digest, False, lambda _: True)
    with pytest.raises(PermissionError, match="denied"):
        rollback_skill_revision(manager, store, "notes-v2", digest, True, lambda _: False)

    def change_during_approval(_):
        manager.set_enabled("notes-v2", False)
        return True

    with pytest.raises(ValueError, match="currently"):
        rollback_skill_revision(manager, store, "notes-v2", digest, True, change_during_approval)
    assert not manager.active()
    assert not any(e["event"] == "revision-rolled-back" for e in store.skill_events("notes-v2"))


def test_rollback_rejects_changed_files_missing_review_and_failed_write(versions, monkeypatch):
    manager, store, source, child = versions
    digest = skill_rollback_review(manager, store, "notes-v2")["review"]["review_sha256"]
    state_before = manager.state_path.read_bytes()
    import omnix.skills_manager as module
    with monkeypatch.context() as patch:
        patch.setattr(module.os, "replace", lambda *_: (_ for _ in ()).throw(OSError("fixture failure")))
        with pytest.raises(OSError):
            rollback_skill_revision(manager, store, "notes-v2", digest, True, lambda _: True)
    assert manager.state_path.read_bytes() == state_before
    assert {s.name for s in manager.active()} == {"notes-v2"}
    path = manager.install_root / "notes-v1" / "SKILL.md"
    path.write_text(path.read_text(encoding="utf-8") + "\nChanged", encoding="utf-8")
    with pytest.raises(PermissionError):
        skill_rollback_review(manager, store, "notes-v2")
    assert manager.state_path.read_bytes() == state_before


def test_rollback_requires_unique_recorded_lineage(versions):
    manager, store, source, child = versions
    store.record_skill_event("notes-v2", "revision-staged", revision_detail("notes-v1", source, child))
    with pytest.raises(ValueError, match="unambiguous"):
        skill_rollback_review(manager, store, "notes-v2")


def test_rollback_rejects_parent_enabled_during_approval(versions):
    manager, store, source, child = versions
    digest = skill_rollback_review(manager, store, "notes-v2")["review"]["review_sha256"]

    def enable_parent(_):
        manager.set_enabled("notes-v1", True, source)
        return True

    with pytest.raises(PermissionError, match="already enabled"):
        rollback_skill_revision(manager, store, "notes-v2", digest, True, enable_parent)
    assert {s.name for s in manager.active()} == {"notes-v1", "notes-v2"}
    assert not any(e["event"] == "revision-rolled-back" for e in store.skill_events("notes-v2"))
