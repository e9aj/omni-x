import pytest

from omnix.task_service import TaskService


def test_structured_objective_keeps_constraints_out_of_milestones():
    objective = """Produce a local evidence report.

Acceptance criteria:
1. The report lists the reviewed sources.
2. The report identifies unresolved questions
   with a reference to each source.

Constraints:
- Use local fixtures only.
- Do not send the report externally."""
    draft = TaskService.suggest_goal_milestones(objective)
    assert draft["source_objective"] == objective
    assert draft["method"] == "structured_criteria"
    assert draft["acceptance_criteria"] == [
        "The report lists the reviewed sources.",
        "The report identifies unresolved questions with a reference to each source.",
    ]
    assert "local fixtures" in draft["source_objective"]


def test_markdown_heading_and_single_deliverable_are_supported():
    draft = TaskService.suggest_goal_milestones("Prepare a summary.\n## Deliverables\n- A bounded local summary.\n## Scope\nLocal only.")
    assert draft["acceptance_criteria"] == ["A bounded local summary."]


@pytest.mark.parametrize("section", [
    "Acceptance criteria:\n- First\n  - Nested",
    "Acceptance criteria:\nUnlabelled prose",
    "Acceptance criteria:\n- Same\n- Same",
    "Acceptance criteria:\n- One\nDeliverables:\n- Two",
    "Acceptance criteria:\n```\n- Example\n```",
    "Acceptance criteria:\n" + "\n".join(f"- Criterion {i}" for i in range(11)),
    "Acceptance criteria:\n- " + "x" * 501,
    "Acceptance criteria:\n- password=synthetic-secret",
])
def test_ambiguous_or_unbounded_structured_drafts_fail_closed(section):
    with pytest.raises(ValueError):
        TaskService.suggest_goal_milestones("Prepare a local report.\n" + section)


def test_fenced_example_is_not_treated_as_a_criteria_section():
    with pytest.raises(ValueError, match="outside the block"):
        TaskService.suggest_goal_milestones("Example only:\n```\nAcceptance criteria:\n- Example\n```")
