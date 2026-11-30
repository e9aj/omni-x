import json
import threading

import pytest

from omnix.task_service import TaskService


def test_parallel_delegation_runs_concurrently_and_preserves_order():
    service = object.__new__(TaskService)
    service._stop = threading.Event()
    barrier = threading.Barrier(2, timeout=3)
    def delegate(parent, cancel, prompt, role, **kwargs):
        barrier.wait()
        return json.dumps({"child_job_id": prompt, "role": role, "result": prompt})
    service._delegate_for_job = delegate
    result = service.delegate_parallel("parent", threading.Event(), [{"prompt": "a", "role": "analyst"}, {"prompt": "b", "role": "reviewer"}])
    assert result["state"] == "completed"
    assert [item["result"] for item in result["children"]] == ["a", "b"]


def test_parallel_delegation_validates_before_launch_and_reports_failures():
    service = object.__new__(TaskService)
    service._stop = threading.Event()
    calls = []
    def delegate(*args):
        calls.append(args)
        raise RuntimeError("private provider error")
    service._delegate_for_job = delegate
    with pytest.raises(ValueError):
        service.delegate_parallel("parent", threading.Event(), [{"prompt": "ok"}, {"prompt": ""}])
    assert not calls
    result = service.delegate_parallel("parent", threading.Event(), [{"prompt": "ok"}])
    assert result == {"state": "failed", "children": [{"state": "failed", "role": "specialist"}], "synthesis": "specialist (failed):\nNo result available."}
