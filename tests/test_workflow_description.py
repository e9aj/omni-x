import json

import pytest

from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService
from omnix.workflow import WorkflowRunner
from omnix.workflow_description import draft_workflow_description


def test_local_description_previews_and_runs_without_provider(tmp_path, monkeypatch):
    store = Store(tmp_path / "description.sqlite")
    service = TaskService(Settings(), store=store)
    monkeypatch.setattr("omnix.task_service.AgentRuntime", lambda *_a, **_kw: pytest.fail("provider started"))
    try:
        source = '1. Local text: "  hello world  "\n2. Trim previous output\n3. Replace "world" with "OMNI-X" in previous output\n4. Uppercase previous output.'
        draft = service.workflow_draft_from_description(source)
        nodes = draft["definition"]["nodes"]
        assert [node["action"] for node in nodes] == ["text"] * 4
        assert nodes[2]["payload"] == {"operation": "replace", "source_step": "step-2", "find": "world", "replace": "OMNI-X"}
        assert store.workflows() == [] and store.workflow_runs() == []
        preview = service.preview_workflow_text(draft["definition"])
        assert preview["outputs"][-1]["text"] == "HELLO OMNI-X"
        assert store.workflows() == [] and store.workflow_runs() == []
        ident = store.save_workflow(draft["name"], draft["definition"])
        assert service.run_workflow(ident)["result"]["step-4"] == "HELLO OMNI-X"
    finally:
        service.close()
        store.db.close()


def test_mixed_description_keeps_agent_instructions_explicit():
    draft = draft_workflow_description('Review the brief\nTrim previous output\nWrite a summary')
    nodes = draft["definition"]["nodes"]
    assert [node["action"] for node in nodes] == ["agent", "text", "agent"]
    assert nodes[1]["depends_on"] == ["step-1"]
    assert nodes[1]["payload"] == {"operation": "trim", "source_step": "step-1"}
    assert nodes[2]["payload"] == {"prompt": "Write a summary"}
    assert WorkflowRunner.plan(TaskService._workflow_steps(draft["definition"])) == [["step-1"], ["step-2"], ["step-3"]]


@pytest.mark.parametrize("source", [
    "Trim previous output", 'Local text: unquoted', 'Replace "x" with "y"',
    'Local text: "bad\\ud800"', 'Local text: "x"\nReplace "" with "y" in previous output',
    "\n".join(["Step"] * 13), "x" * 3001,
])
def test_invalid_local_commands_never_fall_back_to_an_agent(source):
    with pytest.raises(ValueError):
        draft_workflow_description(source)


def test_quoted_values_preserve_escapes_and_unicode():
    source = "Local text: " + json.dumps('café "quoted" 😀\nnext', ensure_ascii=False)
    node, = draft_workflow_description(source)["definition"]["nodes"]
    assert node["payload"]["text"] == 'café "quoted" 😀\nnext'
