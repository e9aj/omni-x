import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


@pytest.mark.parametrize(("objective", "expected"), [
    ("Build a local index and test its search behaviour", ["Build a local index", "Test its search behaviour"]),
    ("Compare the two local reports", ["Identify the items", "Evaluate the items", "Record the differences"]),
    ("Produce a local evidence summary", ["Identify the relevant", "Prepare the requested", "Check the result"]),
    ("Implement the approved local change", ["Identify the requirements", "Produce the requested", "Verify the result"]),
    ("Plan the local migration", ["Identify the scope", "Draft an ordered plan", "Check the plan"]),
])
def test_plain_objective_creates_bounded_editable_outline(tmp_path, objective, expected):
    store = Store(tmp_path / "outline.sqlite")
    service = TaskService(Settings(), store=store, executor=lambda *_args: pytest.fail("Draft must remain inert"))
    try:
        draft = service.suggest_goal_milestones(objective)
        assert draft["source_objective"] == objective
        assert draft["method"] == "objective_outline"
        assert len(draft["acceptance_criteria"]) == len(expected)
        assert all(item.startswith(prefix) and len(item) <= 500
                   for item, prefix in zip(draft["acceptance_criteria"], expected))
        assert store.goals() == [] and store.jobs(10) == []
    finally:
        service.close()
        store.db.close()


@pytest.mark.parametrize("objective", [
    "Do something useful", "Build a local index without changing the original",
    "Review this example. Build something else.", "Plan a change if the owner approves",
    "Compare \"one and test two\"", "Test the index and test the index", "Build " + "x" * 400,
])
def test_ambiguous_objectives_remain_conservative(objective):
    draft = TaskService.suggest_goal_milestones(objective)
    assert draft["method"] == "review_template"
    assert draft["source_objective"] == objective


def test_explicit_criteria_take_precedence_and_secrets_still_rejected():
    draft = TaskService.suggest_goal_milestones("Build a local index; Test the index")
    assert draft["method"] == "explicit_clauses"
    with pytest.raises(ValueError, match="credential"):
        TaskService.suggest_goal_milestones("Build a local index password=synthetic-secret")
