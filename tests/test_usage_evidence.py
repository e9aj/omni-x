import json
from types import SimpleNamespace

import pytest

from omnix.routing import Route
from omnix.runtime import AgentRuntime
from omnix.store import Store
from omnix.usage_evidence import reported_usage, unreported_usage_tasks
from omnix.workforce_matched_comparison import _groups


@pytest.mark.parametrize("usage", [None, {}, {"prompt_tokens": 3},
                                  {"prompt_tokens": True, "completion_tokens": 1},
                                  {"prompt_tokens": -1, "completion_tokens": 1},
                                  {"prompt_tokens": 0, "completion_tokens": 0}])
def test_incomplete_usage_is_not_a_zero_measurement(usage):
    assert reported_usage(usage) is None


def test_incomplete_turn_excludes_entire_task_from_matched_evidence(tmp_path):
    store = Store(tmp_path / "usage.sqlite")
    try:
        runtime = SimpleNamespace(store=store)
        route = Route("fixture", "model")
        AgentRuntime._record_usage(runtime, "partial", route, {"prompt_tokens": 10, "completion_tokens": 2}, 1)
        AgentRuntime._record_usage(runtime, "partial", route, {"prompt_tokens": 5}, 1)
        AgentRuntime._record_usage(runtime, "complete", route, {"prompt_tokens": 8, "completion_tokens": 2}, 1)
        assert unreported_usage_tasks(store.db, ["partial", "complete"]) == {"partial"}
        assert store.db.execute("SELECT COUNT(*) FROM usage WHERE task_id='partial'").fetchone()[0] == 1
        policy = json.dumps({"specialist_tools": [], "specialist_model": None, "specialist_connection_id": None})
        rows = [{"id": ident, "policy_json": policy, "started": 1, "finished": 2, "state": "completed"}
                for ident in ("partial", "complete")]
        matched = _groups(store.db, rows)
        assert [entry["id"] for group in matched.values() for entry in group] == ["complete"]
    finally:
        store.db.close()
