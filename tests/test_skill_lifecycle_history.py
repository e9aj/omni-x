import json

import pytest

from omnix.skill_lifecycle_history import skill_lifecycle_history
from omnix.skill_revision_activation import activate_skill_revision, skill_activation_review
from omnix.skill_revision_history import revision_detail
from omnix.skill_revision_rollback import rollback_skill_revision, skill_rollback_review
from omnix.skills_manager import SkillsManager
from omnix.store import Store


@pytest.fixture
def lifecycle(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    path = tmp_path / "history.sqlite"
    store = Store(path)
    manager = SkillsManager(workspace)
    manager.create_draft("parent", "Notes", "Private synthetic instruction.", lambda _: True)
    source = manager.inspect("parent")["sha256"]
    manager.set_enabled("parent", True, source)
    manager.stage_revision("parent", source, "child", "Notes", "Different synthetic instruction.", lambda _: True)
    child = manager.inspect("child")["sha256"]
    store.record_skill_event("child", "revision-staged", revision_detail("parent", source, child))
    yield manager, store, path
    store.db.close()


def test_recorded_switches_can_be_reviewed_after_restart(lifecycle):
    manager, store, path = lifecycle
    review = skill_activation_review(manager, store, "child")["review"]
    assert activate_skill_revision(manager, store, "child", review["review_sha256"], True, lambda _: True)["history_recorded"]
    review = skill_rollback_review(manager, store, "child")["review"]
    assert rollback_skill_revision(manager, store, "child", review["review_sha256"], True, lambda _: True)["history_recorded"]
    before = manager.state_path.read_bytes()
    page = skill_lifecycle_history(store, "parent")
    assert [e["event"] for e in page["entries"]] == ["revision-rolled-back", "revision-activated"]
    assert skill_lifecycle_history(store, "child")["entries"] == page["entries"]
    assert skill_lifecycle_history(store, "unrelated")["entries"] == []
    assert "synthetic instruction" not in json.dumps(page)
    assert manager.state_path.read_bytes() == before
    reopened = Store(path)
    try:
        assert skill_lifecycle_history(reopened, "parent") == page
    finally:
        reopened.db.close()


def test_history_is_bounded_and_rejects_unrelated_or_corrupt_evidence(lifecycle):
    manager, store, _ = lifecycle
    review = skill_activation_review(manager, store, "child")["review"]
    activate_skill_revision(manager, store, "child", review["review_sha256"], True, lambda _: True)
    event = store.skill_events("child")[-1]
    for _ in range(22):
        store.record_skill_event("child", "revision-activated", event["detail"])
    first = skill_lifecycle_history(store, "parent")
    assert len(first["entries"]) == 20 and first["more"]
    older = skill_lifecycle_history(store, "parent", first["next_before"])
    assert len(older["entries"]) == 3 and not older["more"]
    with pytest.raises(ValueError):
        skill_lifecycle_history(store, "other", first["next_before"])
    with pytest.raises(ValueError):
        skill_lifecycle_history(store, "../parent")
    with pytest.raises(ValueError):
        skill_lifecycle_history(store, "parent", True)
    broken = json.loads(event["detail"])
    broken["source_sha256"] = "c" * 64
    store.record_skill_event("child", "revision-activated", json.dumps(broken, sort_keys=True, separators=(",", ":")))
    with pytest.raises(ValueError, match="evidence"):
        skill_lifecycle_history(store, "child")
    assert {s.name for s in manager.active()} == {"child"}
