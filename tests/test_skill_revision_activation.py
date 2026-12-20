import pytest

from omnix.skill_revision_activation import activate_skill_revision, skill_activation_review
from omnix.skill_revision_history import revision_detail
from omnix.skill_revision_rollback import rollback_skill_revision, skill_rollback_review
from omnix.skills_manager import SkillsManager
from omnix.store import Store


@pytest.fixture
def versions(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = Store(tmp_path / "history.sqlite")
    manager = SkillsManager(workspace)
    manager.create_draft("notes-v1", "Review notes", "Read selected notes.", lambda _: True)
    source = manager.inspect("notes-v1")["sha256"]
    manager.set_enabled("notes-v1", True, source)
    manager.stage_revision("notes-v1", source, "notes-v2", "Review notes", "Read notes carefully.", lambda _: True)
    child = manager.inspect("notes-v2")["sha256"]
    store.record_skill_event("notes-v2", "revision-staged", revision_detail("notes-v1", source, child))
    yield manager, store, source, child
    store.db.close()


def test_switch_and_rollback_keep_both_exact_versions(versions):
    manager, store, source, child = versions
    preview = skill_activation_review(manager, store, "notes-v2")
    assert set(preview["contents"]) == {"notes-v1", "notes-v2"}
    assert preview["policy_changed"] is False
    approved = []
    result = activate_skill_revision(manager, store, "notes-v2", preview["review"]["review_sha256"], True,
                                     lambda action: approved.append(action) or True)
    assert result["activated"] and result["history_recorded"]
    assert source in approved[0] and child in approved[0]
    assert {skill.name for skill in manager.active()} == {"notes-v2"}
    assert manager.inspect("notes-v1")["sha256"] == source
    assert manager.inspect("notes-v2")["sha256"] == child
    rollback = skill_rollback_review(manager, store, "notes-v2")["review"]
    assert rollback_skill_revision(manager, store, "notes-v2", rollback["review_sha256"], True, lambda _: True)["rolled_back"]
    assert {skill.name for skill in manager.active()} == {"notes-v1"}


def test_switch_denial_stale_and_write_failure_are_inert(versions, monkeypatch):
    manager, store, _, _ = versions
    digest = skill_activation_review(manager, store, "notes-v2")["review"]["review_sha256"]
    with pytest.raises(ValueError):
        activate_skill_revision(manager, store, "notes-v2", digest, False, lambda _: True)
    with pytest.raises(PermissionError):
        activate_skill_revision(manager, store, "notes-v2", digest, True, lambda _: False)
    before = manager.state_path.read_bytes()
    import omnix.skills_manager as module
    with monkeypatch.context() as patch:
        patch.setattr(module.os, "replace", lambda *_: (_ for _ in ()).throw(OSError("fixture failure")))
        with pytest.raises(OSError):
            activate_skill_revision(manager, store, "notes-v2", digest, True, lambda _: True)
    assert manager.state_path.read_bytes() == before
    assert {skill.name for skill in manager.active()} == {"notes-v1"}

    def change_during_approval(_):
        manager.set_enabled("notes-v1", False)
        return True

    with pytest.raises(ValueError, match="parent must be enabled"):
        activate_skill_revision(manager, store, "notes-v2", digest, True, change_during_approval)
    assert not manager.active()
    assert not any(event["event"] == "revision-activated" for event in store.skill_events("notes-v2"))


def test_switch_rejects_changed_package_and_ambiguous_lineage(versions):
    manager, store, source, child = versions
    path = manager.install_root / "notes-v2" / "SKILL.md"
    original = path.read_text(encoding="utf-8")
    path.write_text(original + "\nChanged", encoding="utf-8")
    with pytest.raises(PermissionError):
        skill_activation_review(manager, store, "notes-v2")
    path.write_text(original, encoding="utf-8", newline="\n")
    store.record_skill_event("notes-v2", "revision-staged", revision_detail("notes-v1", source, child))
    with pytest.raises(ValueError, match="unambiguous"):
        skill_activation_review(manager, store, "notes-v2")
