"""Permission-controlled workflow execution primitives for TaskService."""

from __future__ import annotations

import threading
import math
import time
from copy import deepcopy
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import Any, Callable


class WorkflowError(RuntimeError):
    pass


def _validate_text_step(step: "WorkflowStep") -> None:
    """Validate bounded, side-effect-free text operations before any work."""
    payload = step.payload
    if not isinstance(payload, dict) or set(payload) - {"operation", "text", "source_step", "find", "replace"}:
        raise WorkflowError("invalid text step")
    operation = payload.get("operation", "literal")
    if not isinstance(operation, str) or operation not in {"literal", "trim", "uppercase", "lowercase", "replace"}:
        raise WorkflowError("invalid text operation")
    source = payload.get("source_step")
    if source is not None and (not isinstance(source, str) or not source or source not in step.depends_on or "text" in payload):
        raise WorkflowError("text source must be an explicit prerequisite")
    text = payload.get("text", "")
    if not isinstance(text, str) or len(text) > 10000:
        raise WorkflowError("text input exceeds the limit")
    if operation == "replace":
        if not isinstance(payload.get("find"), str) or not 1 <= len(payload["find"]) <= 10000 or not isinstance(payload.get("replace"), str) or len(payload["replace"]) > 10000:
            raise WorkflowError("invalid text replacement")
    elif "find" in payload or "replace" in payload:
        raise WorkflowError("replacement fields require replace operation")


def _run_text_step(step: "WorkflowStep", results: dict[str, Any]) -> str:
    payload = step.payload
    source = payload.get("source_step")
    text = results.get(source) if source is not None else payload.get("text", "")
    if not isinstance(text, str) or len(text) > 100000:
        raise WorkflowError("text source must be a bounded text result")
    operation = payload.get("operation", "literal")
    if operation == "trim":
        text = text.strip()
    elif operation == "uppercase":
        text = text.upper()
    elif operation == "lowercase":
        text = text.lower()
    elif operation == "replace":
        find, replacement = payload["find"], payload["replace"]
        if len(text) + text.count(find) * (len(replacement) - len(find)) > 100000:
            raise WorkflowError("text output exceeds the limit")
        text = text.replace(find, replacement)
    if len(text) > 100000:
        raise WorkflowError("text output exceeds the limit")
    return text


@dataclass(frozen=True)
class WorkflowStep:
    id: str
    action: str
    payload: dict[str, Any] = field(default_factory=dict)
    depends_on: tuple[str, ...] = ()
    condition: Callable[[dict[str, Any]], bool] | None = None
    retries: int = 0
    timeout_seconds: float = 30.0


def preview_text_steps(steps: list[WorkflowStep]) -> dict[str, Any]:
    """Evaluate only bounded, pure text operations without starting a workflow run."""
    if not steps or any(step.action != "text" for step in steps):
        raise WorkflowError("text preview requires an entirely text-only workflow")
    if any(step.retries or step.condition is not None for step in steps):
        raise WorkflowError("text preview cannot represent retries or conditions")
    stages = WorkflowRunner.plan(steps)
    by_id = {step.id: step for step in steps}
    results: dict[str, str] = {}
    outputs = []
    total = 0
    for stage in stages:
        for ident in stage:
            value = _run_text_step(by_id[ident], results)
            total += len(value)
            if total > 1_000_000:
                raise WorkflowError("text preview exceeds the total output limit")
            results[ident] = value
            outputs.append({"id": ident, "text": value[:4000], "characters": len(value), "truncated": len(value) > 4000})
    return {"simulation": True, "workflow_run_created": False, "provider_calls_sent": False,
            "approvals_requested": False, "stages": stages, "outputs": outputs}


class WorkflowRunner:
    """Execute a validated workflow with no authority beyond supplied callbacks."""

    def __init__(self, *, agent: Callable[[dict[str, Any], threading.Event], Any] | None = None,
                 integration: Callable[[dict[str, Any], threading.Event], Any] | None = None,
                 external_agent: Callable[[dict[str, Any], threading.Event], Any] | None = None,
                 approve: Callable[[dict[str, Any]], bool] | None = None,
                 audit: Callable[[str, str], None] | None = None, max_workers: int = 3):
        self.agent, self.integration, self.approve, self.audit = agent, integration, approve, audit
        self.external_agent = external_agent
        self.pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="omnix-workflow")

    def _record(self, event: str, detail: str) -> None:
        if self.audit:
            self.audit(event, detail[:500])

    @staticmethod
    def plan(steps: list[WorkflowStep]) -> list[list[str]]:
        """Validate and return dependency stages without executing callbacks."""
        if not steps or len(steps) > 100 or len({step.id for step in steps}) != len(steps):
            raise WorkflowError("workflow steps are invalid")
        by_id = {step.id: step for step in steps}
        if any(step.action not in {"agent", "integration", "external_agent", "approval", "text"} or not math.isfinite(step.timeout_seconds) or step.timeout_seconds <= 0 or step.timeout_seconds > 3600 or step.retries < 0 or step.retries > 3 or (step.action == "external_agent" and step.retries != 0) or any(dep not in by_id for dep in step.depends_on) for step in steps):
            raise WorkflowError("workflow step policy is invalid")
        for step in steps:
            if step.action == "text":
                _validate_text_step(step)
        # Validate the entire graph before any approval or callback can cause
        # side effects, including cycles disconnected from otherwise ready work.
        validated: set[str] = set()
        remaining = set(by_id)
        stages = []
        while remaining:
            ready_ids = {ident for ident in remaining if all(dep in validated for dep in by_id[ident].depends_on)}
            if not ready_ids:
                raise WorkflowError("workflow dependencies contain a cycle")
            stages.append([step.id for step in steps if step.id in ready_ids])
            validated.update(ready_ids)
            remaining.difference_update(ready_ids)
        return stages

    def run(self, steps: list[WorkflowStep], *, cancel: threading.Event | None = None) -> dict[str, Any]:
        if cancel is None:
            cancel = threading.Event()
        self.plan(steps)
        by_id = {step.id: step for step in steps}
        results: dict[str, Any] = {}
        pending = set(by_id)
        while pending:
            if cancel and cancel.is_set():
                self._record("cancelled", "workflow")
                raise WorkflowError("workflow cancelled")
            # Preserve the authored step order for approval prompts and result
            # collection. Set iteration varies between processes and could
            # otherwise present approvals in an unpredictable order.
            ready = [step for step in steps if step.id in pending and all(dep in results for dep in step.depends_on)]
            if not ready:
                raise WorkflowError("workflow dependencies contain a cycle")
            parallel = [step for step in ready if step.action != "approval"]
            approvals = [step for step in ready if step.action == "approval"]
            for step in approvals:
                if cancel and cancel.is_set():
                    self._record("cancelled", "workflow")
                    raise WorkflowError("workflow cancelled")
                if self.approve is None or not self.approve(step.payload):
                    self._record("step_denied", step.id)
                    raise PermissionError(f"workflow approval denied: {step.id}")
                if cancel and cancel.is_set():
                    self._record("cancelled", "workflow")
                    raise WorkflowError("workflow cancelled")
                results[step.id] = {"approved": True}
                pending.remove(step.id)
            # A batch sees the same completed history. Passing the mutable
            # results dictionary made a sibling's output visible depending on
            # thread scheduling and could change conditions and provider input.
            try:
                snapshots = {step.id: deepcopy(results) for step in parallel}
            except Exception as exc:
                raise WorkflowError("workflow results cannot be isolated") from exc
            futures = {}
            for step in parallel:
                future = self.pool.submit(self._run_step, step, snapshots[step.id], cancel)
                # The deadline includes queueing and all retries, rather than
                # starting only when this future happens to be collected.
                futures[future] = (step, time.monotonic() + step.timeout_seconds * (step.retries + 1))
            outstanding = set(futures)
            batch_results = {}
            try:
                while outstanding:
                    if cancel.is_set():
                        raise WorkflowError("workflow cancelled")
                    now = time.monotonic()
                    expired = [future for future in outstanding if not future.done() and now >= futures[future][1]]
                    if expired:
                        raise WorkflowError(f"workflow step timed out: {futures[expired[0]][0].id}")
                    remaining = min(max(0.0, futures[future][1] - now) for future in outstanding)
                    completed, _ = wait(outstanding, timeout=min(0.1, remaining), return_when=FIRST_COMPLETED)
                    for future in completed:
                        step, _ = futures[future]
                        batch_results[step.id] = future.result()
                        outstanding.remove(future)
            except Exception:
                cancel.set()
                for sibling in outstanding:
                    sibling.cancel()
                raise
            for step in parallel:
                results[step.id] = batch_results[step.id]
                pending.remove(step.id)
        self._record("completed", str(len(results)))
        return results

    def _run_step(self, step: WorkflowStep, results: dict[str, Any], cancel: threading.Event | None) -> Any:
        if step.condition and not step.condition(results):
            self._record("step_skipped", step.id)
            return {"skipped": True}
        if step.action == "text":
            if cancel and cancel.is_set():
                raise WorkflowError("workflow cancelled")
            self._record("step_started", step.id)
            result = _run_text_step(step, results)
            self._record("step_completed", step.id)
            return result
        callback = self.agent if step.action == "agent" else self.external_agent if step.action == "external_agent" else self.integration
        if callback is None:
            raise WorkflowError(f"workflow action is unavailable: {step.action}")
        last: Exception | None = None
        for attempt in range(step.retries + 1):
            if cancel and cancel.is_set():
                raise WorkflowError("workflow cancelled")
            try:
                self._record("step_started", step.id)
                result = callback({**step.payload, "results": dict(results)}, cancel or threading.Event())
                self._record("step_completed", step.id)
                return result
            except Exception as exc:
                last = exc
                self._record("step_retry", step.id)
        assert last is not None
        raise WorkflowError(f"workflow step failed: {step.id}") from last

    def close(self) -> None:
        self.pool.shutdown(wait=True, cancel_futures=True)
