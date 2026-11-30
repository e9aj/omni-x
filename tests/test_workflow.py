import threading
import time

import pytest

from omnix.workflow import WorkflowError, WorkflowRunner, WorkflowStep


def test_workflow_runs_condition_parallel_retry_and_approval():
    attempts = {"retry": 0}
    runner = WorkflowRunner(
        agent=lambda payload, cancel: payload["value"],
        integration=lambda payload, cancel: (_ for _ in ()).throw(RuntimeError("retry")) if (attempts.__setitem__("retry", attempts["retry"] + 1) or attempts["retry"] < 2) else "integration-ok",
        approve=lambda payload: payload["allow"],
    )
    try:
        result = runner.run([
            WorkflowStep("first", "agent", {"value": "agent-ok"}),
            WorkflowStep("approval", "approval", {"allow": True}, depends_on=("first",)),
            WorkflowStep("retry", "integration", depends_on=("approval",), retries=1),
        ])
        assert result["first"] == "agent-ok"
        assert result["retry"] == "integration-ok"
        assert attempts["retry"] == 2
    finally:
        runner.close()


def test_workflow_denial_and_cycles_fail_closed():
    runner = WorkflowRunner(approve=lambda payload: False)
    try:
        with pytest.raises(PermissionError):
            runner.run([WorkflowStep("approval", "approval", {})])
        with pytest.raises(WorkflowError, match="cycle"):
            runner.run([WorkflowStep("a", "approval", depends_on=("b",)), WorkflowStep("b", "approval", depends_on=("a",))])
    finally:
        runner.close()


def test_ready_approvals_follow_authored_order():
    seen = []
    runner = WorkflowRunner(approve=lambda payload: seen.append(payload["name"]) or True)
    try:
        runner.run([WorkflowStep("z", "approval", {"name": "first"}),
                    WorkflowStep("a", "approval", {"name": "second"})])
        assert seen == ["first", "second"]
    finally:
        runner.close()


def test_disconnected_cycle_is_rejected_before_any_action():
    calls = []
    runner = WorkflowRunner(agent=lambda payload, cancel: calls.append("executed"), approve=lambda payload: calls.append("approved") or True)
    try:
        with pytest.raises(WorkflowError, match="cycle"):
            runner.run([WorkflowStep("ready", "agent"), WorkflowStep("approval", "approval"),
                        WorkflowStep("a", "agent", depends_on=("b",)), WorkflowStep("b", "agent", depends_on=("a",))])
        assert calls == []
    finally:
        runner.close()


def test_workflow_cancellation_is_observed():
    cancel = threading.Event()
    cancel.set()
    runner = WorkflowRunner(agent=lambda payload, event: "never")
    try:
        with pytest.raises(WorkflowError, match="cancelled"):
            runner.run([WorkflowStep("a", "agent")], cancel=cancel)
    finally:
        runner.close()


def test_workflow_failure_sets_shared_cancellation():
    cancel = threading.Event()
    def fail(_payload, _cancel):
        raise ValueError("fixture")
    runner = WorkflowRunner(agent=fail)
    try:
        with pytest.raises(WorkflowError, match="step failed"):
            runner.run([WorkflowStep("failure", "agent")], cancel=cancel)
        assert cancel.is_set()
    finally:
        runner.close()


def test_parallel_failure_cancels_earlier_sibling_without_waiting_for_its_timeout():
    started = threading.Event()
    stopped = threading.Event()
    cancel = threading.Event()
    def agent(payload, event):
        if payload["name"] == "slow":
            started.set()
            assert event.wait(3)
            stopped.set()
            return "cancelled"
        assert started.wait(2)
        raise ValueError("fixture failure")
    runner = WorkflowRunner(agent=agent, max_workers=2)
    try:
        start = time.monotonic()
        with pytest.raises(WorkflowError, match="step failed"):
            runner.run([WorkflowStep("slow", "agent", {"name": "slow"}, timeout_seconds=2),
                        WorkflowStep("failure", "agent", {"name": "failure"}, timeout_seconds=2)], cancel=cancel)
        assert time.monotonic() - start < 1.5
        assert cancel.is_set() and stopped.wait(1)
    finally:
        cancel.set()
        runner.close()


def test_cancellation_during_approval_prevents_ready_action():
    cancel = threading.Event()
    calls = []
    def approve(_payload):
        cancel.set()
        return True
    runner = WorkflowRunner(agent=lambda payload, event: calls.append("action"), approve=approve)
    try:
        with pytest.raises(WorkflowError, match="cancelled"):
            runner.run([WorkflowStep("approval", "approval"), WorkflowStep("action", "agent")], cancel=cancel)
        assert calls == []
    finally:
        runner.close()


def test_parallel_steps_observe_same_completed_history():
    first_finished = threading.Event()
    observations = {}

    def agent(payload, cancel):
        if payload["name"] == "slow":
            assert first_finished.wait(3)
        observations[payload["name"]] = payload["results"]
        if payload["name"] == "fast":
            first_finished.set()
        return payload["name"]

    runner = WorkflowRunner(agent=agent, max_workers=2)
    try:
        result = runner.run([WorkflowStep("fast", "agent", {"name": "fast"}),
                             WorkflowStep("slow", "agent", {"name": "slow"})])
        assert result == {"fast": "fast", "slow": "slow"}
        assert observations == {"fast": {}, "slow": {}}
    finally:
        runner.close()


def test_parallel_steps_cannot_mutate_sibling_or_recorded_nested_results():
    mutated = threading.Event()
    observations = []

    def agent(payload, cancel):
        name = payload["name"]
        if name == "source":
            return {"items": ["original"]}
        if name == "mutator":
            payload["results"]["source"]["items"].append("changed")
            mutated.set()
        else:
            assert mutated.wait(3)
            observations.append(payload["results"]["source"]["items"][:])
        return name

    runner = WorkflowRunner(agent=agent, max_workers=2)
    try:
        result = runner.run([WorkflowStep("source", "agent", {"name": "source"}),
                             WorkflowStep("mutator", "agent", {"name": "mutator"}, depends_on=("source",)),
                             WorkflowStep("observer", "agent", {"name": "observer"}, depends_on=("source",))])
        assert observations == [["original"]]
        assert result["source"] == {"items": ["original"]}
    finally:
        runner.close()
