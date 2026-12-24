"""Durable OMNI-X task service.

OMNI-X owns schedule parsing, the durable worker ledger and execution policy.
The service does not open an external scheduler or agent-owned store.
"""
from __future__ import annotations

import json
import hashlib
import math
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from .config import Settings
from .scheduling import parse_schedule
from .runtime_factory import create_agent_runtime as AgentRuntime
from .store import Store, _LEARNING_SECRET_MARKERS, _goal_criterion_key, _goal_dispatch_checkpoint
from .callback_contract import call_with_optional_deadline
from .runtime_policy import install_runtime_guards
from .worker_lock import WorkerLock
from .dispatch_resources import DispatchResources, SAMPLE_SECONDS

if TYPE_CHECKING:
    from .workflow import WorkflowStep


def _settings_binding(settings: Settings) -> dict:
    """Bind routing without persisting endpoint URLs or credentials."""
    def identifier(value):
        return isinstance(value, str) and 0 < len(value) <= 200 and not re.search(r"[\x00-\x1f\x7f]", value)
    if (not isinstance(settings, Settings) or not identifier(settings.provider) or not identifier(settings.model)
            or not isinstance(settings.base_url, str) or not isinstance(settings.nemotron_local_endpoint, str)
            or len(settings.base_url) > 4096 or len(settings.nemotron_local_endpoint) > 4096
            or not isinstance(settings.free_models, list) or len(settings.free_models) > 2000
            or not all(identifier(model) for model in settings.free_models)
            or not isinstance(settings.mode, str) or settings.mode not in {"FREE", "SMART", "PERFORMANCE"}
            or not isinstance(settings.tool_policy, str) or settings.tool_policy not in {"deny", "ask", "allow"} or type(settings.allow_paid) is not bool
            or type(settings.max_cost_usd) not in (int, float) or not math.isfinite(settings.max_cost_usd)
            or settings.max_cost_usd < 0):
        raise RuntimeError("Current task policy is unavailable")
    route = [settings.base_url, settings.nemotron_local_endpoint if settings.provider == "nemotron-local" else ""]
    if settings.provider == "nemotron-local":
        from .nemotron_endpoint import local_nemotron_wire_model
        from .nemotron_thinking import local_thinking_kwargs
        from .nemotron_usage import local_usage_kwargs
        try:
            wire_model = local_nemotron_wire_model(settings)
            thinking = local_thinking_kwargs(settings)
            usage = local_usage_kwargs(settings)
        except ValueError:
            raise RuntimeError("Current task policy is unavailable") from None
        if settings.nemotron_local_alias:
            route.append(wire_model)
        # Preserve existing default-route bindings while detecting explicit changes.
        if thinking:
            route.append(thinking)
        if usage:
            route.append(usage)
    endpoint = json.dumps(route, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return {"version": 1, "provider": settings.provider, "model": settings.model,
            "endpoint_sha256": hashlib.sha256(endpoint).hexdigest(),
            "free_models": list(dict.fromkeys(settings.free_models))}


def _task_policy(settings: Settings) -> dict:
    binding = _settings_binding(settings)
    return {"mode": settings.mode, "allow_paid": settings.allow_paid, "max_cost_usd": settings.max_cost_usd,
            "tool_policy": settings.tool_policy, "settings_binding": binding}


def _parse_schedule(value: str) -> tuple[str, float, float | None]:
    """Return kind, first due epoch, recurrence seconds (None = one-shot)."""
    return parse_schedule(value)


def _idle_wait_timeout(next_run_at: float | None, now: float, maximum: float = 30.0) -> float:
    """Bound idle worker sleep by the next schedule while tolerating clock shifts."""
    if not isinstance(maximum, (int, float)) or maximum <= 0:
        raise ValueError("maximum idle wait must be positive")
    if next_run_at is None:
        return float(maximum)
    return min(float(maximum), max(0.05, float(next_run_at) - float(now)))


class _WorkflowStop:
    """Combine caller cancellation with an internal sibling-stop signal."""
    def __init__(self, caller: threading.Event):
        self.caller = caller
        self.internal = threading.Event()

    def is_set(self) -> bool:
        return self.caller.is_set() or self.internal.is_set()

    def set(self) -> None:
        self.internal.set()


class TaskService:
    """One durable queue for schedules, background jobs and child agents."""

    def __init__(self, settings: Settings, store: Store | None = None, workspace: Path | None = None,
                 approver: Callable[[str], bool] | None = None, executor: Callable[[str, str | None], str] | None = None,
                 max_workers: int = 2, cancellable_approver: Callable[[str, threading.Event], bool] | None = None,
                 settings_provider: Callable[[], Settings] | None = None):
        if max_workers <= 0:
            raise ValueError("max_workers must be greater than 0")
        self.settings, self.store = settings, store or Store()
        self.settings_provider = settings_provider or (lambda: self.settings)
        self.workspace, self.approver = Path(workspace or Path.cwd()).resolve(), approver
        self.cancellable_approver = cancellable_approver
        self._executor = executor
        self._max_workers = max_workers
        self._dispatch_resources = DispatchResources()
        self._pool_lock = threading.Lock()
        self._worker_pool = None
        self._stop = threading.Event(); self._wake = threading.Event(); self._thread: threading.Thread | None = None
        self._cancel: dict[str, threading.Event] = {}
        self._workflow_cancel: dict[str, threading.Event] = {}
        self._inflight: set[str] = set()
        self._inflight_lock = threading.Lock()
        self._child_threads: set[threading.Thread] = set()
        self._child_threads_lock = threading.Lock()
        self._delegation_slots = threading.BoundedSemaphore(max(1, max_workers * 3))
        self._start_lock = threading.Lock()
        # Startup recovery and an in-process owner Start/Resume must not
        # inspect the same active, not-yet-queued milestone concurrently.
        self._goal_activation_lock = threading.RLock()
        self._worker_lock = WorkerLock(self.store.path)
        self._recovered = False
        try:
            acquired = self._worker_lock.acquire()
        except Exception:
            self._worker_lock.close()
            raise
        if acquired:
            try:
                self.store.recover_orphaned_jobs()
                self.store.recover_interrupted_queue_dispatches()
            finally:
                self._worker_lock.close()
            # An idle service must not prevent another host from running the
            # queue. Reacquire and recheck recovery when this service starts.
            self._worker_lock = WorkerLock(self.store.path)

    @property
    def _pool(self):
        """Create execution machinery only when a job actually needs it."""
        with self._pool_lock:
            if self._stop.is_set():
                raise RuntimeError("Task service is stopping")
            if self._worker_pool is None:
                from concurrent.futures import ThreadPoolExecutor
                self._worker_pool = ThreadPoolExecutor(max_workers=self._max_workers, thread_name_prefix="omnix-worker")
            return self._worker_pool

    def start(self) -> None:
        with self._start_lock:
            if self._thread and self._thread.is_alive(): return
            self._thread = threading.Thread(target=self._loop, name="omnix-task-service", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._stop.set(); self._wake.set()
        for event in list(self._cancel.values()) + list(self._workflow_cancel.values()):
            event.set()
        # The caller may close the shared SQLite connection immediately after
        # close() returns. Never leave the poller using it after a timed join.
        if self._thread: self._thread.join()
        # Closing an idle service must not import or construct an executor.
        # The stop flag prevents a concurrent first-use from creating one.
        with self._pool_lock:
            pool = self._worker_pool
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)
        while True:
            with self._child_threads_lock:
                children = list(self._child_threads)
            if not children:
                break
            for child in children:
                child.join()
        # Never hand the queue to a new owner while this poller might still run.
        if not self._thread or not self._thread.is_alive():
            self._worker_lock.close()

    def _approve(self, action: str, cancel: threading.Event, deadline: float | None = None) -> bool:
        if cancel.is_set():
            return False
        if self.cancellable_approver:
            return bool(call_with_optional_deadline(self.cancellable_approver, action, cancel, deadline=deadline)) and not cancel.is_set()
        return bool(self.approver and call_with_optional_deadline(self.approver, action, deadline=deadline)) and not cancel.is_set()

    def schedule(self, prompt: str, schedule: str, *, start_worker: bool = True) -> str:
        kind, first, _ = _parse_schedule(schedule)
        ident = self.store.create_schedule(prompt, schedule, kind, first,
                                           task_policy=_task_policy(self.settings_provider()))
        if start_worker:
            self.start(); self._wake.set()
        return ident

    def schedule_workflow(self, workflow_id: str, schedule: str) -> str:
        definition = self._saved_workflow(workflow_id)
        policy = self._workflow_execution_policy(workflow_id, definition)
        kind, first, _ = _parse_schedule(schedule)
        ident = self.store.create_schedule("workflow:" + workflow_id, schedule, kind, first,
                                           workflow_id=workflow_id, task_policy=policy)
        self.start(); self._wake.set(); return ident

    def _validated_goal_workforce(self, workforce_id: str | None, workforce_revision: str | None) -> dict | None:
        if workforce_id is None and workforce_revision is None:
            return None
        version = self.store.goal_workforce_version(workforce_id, workforce_revision)
        if not version or not isinstance(version.get("tasks"), list):
            raise ValueError("selected Workforce revision is unavailable")
        if any(item.get("connection_id") for item in version["tasks"] if isinstance(item, dict)):
            raise ValueError("Goal Mode supports native Workforce agents only; external delegation requires a separate explicit swarm action")
        self._validate_workforce(version.get("name"), version["tasks"], version.get("shared_context", ""))
        return version

    def create_goal(self, objective: str, acceptance_criteria: list[str], priority: str = "normal", request_limit: int = 20, token_limit: int = 100000, paid_authorized: bool = False, workforce_id: str | None = None, workforce_revision: str | None = None) -> dict:
        """Create an owner-reviewable goal; each criterion becomes one finite milestone."""
        self._validated_goal_workforce(workforce_id, workforce_revision)
        return self.store.create_goal(objective, acceptance_criteria, priority, request_limit, token_limit, paid_authorized, workforce_id, workforce_revision)

    @staticmethod
    def suggest_goal_milestones(objective: str) -> dict:
        """Draft bounded criteria locally; the owner must edit, save and start separately."""
        if (not isinstance(objective, str) or not objective.strip() or len(objective) > 3000
                or "\x00" in objective or _LEARNING_SECRET_MARKERS.search(objective)):
            raise ValueError("goal objective is invalid or appears to contain a credential")
        source = objective.strip()
        from .goal_decomposition import structured_goal_criteria
        structured = structured_goal_criteria(source)
        if structured is not None:
            return {"source_objective": source, "acceptance_criteria": structured, "method": "structured_criteria",
                    "disclosure": "Local draft from the labelled criteria list. Other sections remain in the objective. Review and edit every criterion before creating or starting a goal."}
        clauses: list[str] = []
        seen: set[str] = set()
        for line in source.splitlines():
            fragments = re.split(r";(?=\s|$)", line)
            # A single-line objective can already specify an ordered plan.
            # Recognise only explicit sentence-boundary markers; ordinary
            # prose remains the conservative editable review template.
            if len(fragments) == 1 and re.match(r"^\s*First,\s", line, re.I):
                ordered = re.split(r"(?<=[.!?])\s+(?=(?:Then|Next|Finally),\s)", line, flags=re.I)
                if len(ordered) >= 2:
                    fragments = ordered
            for fragment in fragments:
                item = re.sub(r"^(?:[-*•]\s+|\d{1,2}[.)]\s+)", "", fragment.strip()).strip()
                if len(fragments) >= 2 and re.match(r"^(?:First|Then|Next|Finally),\s", item, re.I):
                    item = re.sub(r"^(?:First|Then|Next|Finally),\s+", "", item, flags=re.I)
                if not item:
                    continue
                if len(item) > 500:
                    if len(source.splitlines()) > 1 or len(fragments) > 1:
                        raise ValueError("each suggested milestone must be 500 characters or fewer")
                    clauses = []
                    break
                # Match the durable goal validator so an owner can save the
                # reviewed draft without a second duplicate-work surprise.
                key = _goal_criterion_key(item)
                if key not in seen:
                    clauses.append(item)
                    seen.add(key)
            if len(clauses) > 10:
                raise ValueError("goal draft must contain at most 10 distinct milestones")
        if len(clauses) >= 2:
            criteria = clauses
            method = "explicit_clauses"
        else:
            from .goal_objective_outline import objective_outline
            outline = objective_outline(source)
            if outline:
                criteria = outline
                method = "objective_outline"
            else:
                criteria = [
                    "Define the deliverable, scope and verifiable evidence for this objective.",
                    "Complete the agreed deliverable within the current permissions and budget.",
                    "Check the delivered result against the objective and record evidence for owner review.",
                ]
                method = "review_template"
        return {"source_objective": source, "acceptance_criteria": criteria, "method": method,
                "disclosure": "Local deterministic suggestion only. Nothing was saved, executed or sent to a provider. Review and edit every criterion before creating a goal; starting the saved goal is a separate action."}

    def _queue_goal_step(self, goal: dict, expected_resume_policy: str | None = None,
                         expected_resume_plan: str | None = None, expected_initial_start: bool = False) -> str:
        index = int(goal["current_step"])
        if goal["state"] != "active" or not 0 <= index < len(goal["steps"]):
            raise ValueError("goal has no runnable milestone")
        settings = self.settings_provider()
        policy = _task_policy(settings)
        policy["allow_paid"] = settings.allow_paid is True and goal["paid_authorized"] is True
        if expected_resume_policy is not None:
            from .goal_reviewed_resume import resume_plan_digest, resume_policy_digest
            if resume_policy_digest(policy) != expected_resume_policy:
                raise ValueError("The current execution policy changed. Review resume again.")
            if not expected_resume_plan or resume_plan_digest(goal, initial=expected_initial_start) != expected_resume_plan:
                raise ValueError("The goal plan changed. Review resume again.")
        policy["request_budget_id"] = goal["id"]
        step = goal["steps"][index]
        if step.get("automatic_check_retry"):
            from .goal_check_retry import retry_dispatch_policy
            retry_dispatch_policy(goal, step, settings, policy, self.store)
        checkpoint = _goal_dispatch_checkpoint(goal)
        from .goal_handoff_preview import goal_step_prompt_parts
        step_prompt, team, specialist_suffixes, _ = goal_step_prompt_parts(self, goal, index)
        if team:
            specialists = []
            for member, suffix in zip(team["tasks"], specialist_suffixes):
                assignment = f"Goal milestone:\n{step_prompt}{suffix}"
                if len(assignment) > 10000:
                    raise ValueError("Goal milestone and Workforce instructions exceed the specialist prompt limit")
                specialists.append({"role": member["role"], "prompt": assignment,
                                    "model": member.get("model"), "allowed_tools": member.get("allowed_tools") or [],
                                    "agent_id": member.get("agent_id"), "workforce_id": goal["workforce_id"],
                                    "workforce_name": team["name"], "workforce_revision": goal["workforce_revision"]})
            self._validate_specialists(specialists, "")
            policy["swarm_tasks"] = specialists
        try:
            task_id = self.store.queue_goal_step(goal["id"], index, policy, prompt=step_prompt,
                                                 expected_step_id=step["id"], expected_checkpoint=checkpoint)
        except ValueError as error:
            if str(error) not in {"goal milestone was already queued", "goal is not ready to queue this milestone"}:
                raise
            # Recovery and an explicit start can observe the same pending step.
            # The winner may have finished before this attempt acquires the
            # store lock. Reuse only its exact cursor-bound job while the goal
            # remains active; never queue a second milestone or revive a stop.
            current_goal = self.store.get_goal(goal["id"])
            if (not current_goal or current_goal["state"] != "active" or
                    current_goal["current_step"] != index):
                raise
            current_step = current_goal["steps"][index]
            if current_step.get("id") != step["id"] or current_step.get("state") not in {"running", "completed"}:
                raise
            task_id = current_step.get("job_id")
            existing = self.store.job(task_id) if task_id else None
            if not existing or existing["state"] not in {"queued", "running", "completed"}:
                raise
        self.start(); self._wake.set()
        return task_id

    def _queue_goal_cursor_if_ready(self, goal: dict | None) -> str | None:
        if not goal or goal.get("state") != "active":
            return None
        from .goal_check_retry import prepare_corrective_retry
        if prepare_corrective_retry(self, goal):
            goal = self.store.get_goal(goal["id"])
        original_goal = goal
        verified = self.store.auto_verify_goal_result(goal["id"])
        if verified is not None:
            goal = verified
            if goal.get("state") != "active":
                return None
        index = int(goal.get("current_step", -1))
        steps = goal.get("steps") or []
        if not 0 <= index < len(steps):
            return None
        step = steps[index]
        if step.get("state") != "pending" or step.get("job_id") or step.get("task_state"):
            return None
        try:
            return self._queue_goal_step(goal)
        except Exception:
            # Only this call's successful automatic verification proves the
            # successor. The store checks its exact pending identity again in
            # the same transaction, so a later cursor or queued job wins.
            if verified is not None and goal.get("state") == "active":
                original_index = original_goal.get("current_step")
                original_steps = original_goal.get("steps") or []
                if (type(original_index) is int and 0 <= original_index < len(original_steps)
                        and index == original_index + 1 and index < len(steps)
                        and steps[original_index].get("id") == original_steps[original_index].get("id")
                        and steps[original_index].get("job_id") == original_steps[original_index].get("job_id")
                        and steps[original_index].get("job_id")
                        and steps[original_index].get("state") == "accepted"
                        and isinstance(original_steps[original_index].get("automatic_json_check"), dict)):
                    self.store.pause_blocked_goal_continuation(goal["id"], index, step["id"])
            raise

    def _pause_blocked_goal_cursor(self, goal: dict | None) -> bool:
        if not goal or goal.get("state") != "active":
            return False
        index = int(goal.get("current_step", -1))
        steps = goal.get("steps") or []
        if not 0 <= index < len(steps):
            return False
        return self.store.pause_blocked_goal_continuation(goal["id"], index, steps[index]["id"])

    def _reconcile_goal_descendant(self, job_id: str) -> None:
        """Wake an opted-in Goal check when its last specialist settles."""
        from .goal_tree_settlement import goal_for_settled_descendant, pause_failed_goal_reconciliation
        try:
            binding = goal_for_settled_descendant(self.store, job_id)
        except Exception:
            # Ownership could not be established. Recovery can inspect it later.
            return
        if not binding:
            return
        goal_id, root_id = binding
        try:
            goal = self.store.advance_goal_after_completed_job(root_id)
            if goal and goal["id"] == goal_id:
                self._queue_goal_cursor_if_ready(goal)
        except Exception:
            # A different cursor may have advanced concurrently. Only the
            # original bound root can be paused by this reconciliation.
            try:
                pause_failed_goal_reconciliation(self.store, goal_id, root_id)
            except Exception:
                return

    def _recover_goal_execution(self) -> None:
        """Resume only goals already explicitly started; never retry uncertain failed calls."""
        with self._goal_activation_lock:
            self._recover_goal_execution_locked()

    def _recover_goal_execution_locked(self) -> None:
        after_id = ""
        while not self._stop.is_set():
            batch = self.store.active_goal_batch(after_id, 100)
            if not batch:
                break
            after_id = batch[-1]["id"]
            for goal in batch:
                if self._stop.is_set():
                    return
                try:
                    self._recover_one_goal(goal)
                except Exception:
                    # A damaged or unexpectedly unreadable checkpoint must not
                    # prevent unrelated goals from recovering. Keep this goal
                    # inert and require its owner to review the saved state.
                    try:
                        # Use the recovered snapshot's exact cursor. A fresh
                        # cursor may belong to a concurrent owner action.
                        index = goal.get("current_step")
                        steps = goal.get("steps") or []
                        if type(index) is int and 0 <= index < len(steps):
                            step = steps[index]
                            if step.get("job_id"):
                                from .goal_tree_settlement import pause_failed_goal_reconciliation
                                job = self.store.job(step["job_id"])
                                if job and job["state"] in {"failed", "cancelled"}:
                                    policy = json.loads(job["policy_json"] or "{}")
                                    if isinstance(policy, dict) and policy.get("goal_id") == goal["id"] and policy.get("goal_step_id") == step["id"]:
                                        for child_id in self.store.pause_terminal_goal_after_job(step["job_id"]):
                                            child_cancel = self._cancel.get(child_id)
                                            if child_cancel:
                                                child_cancel.set()
                                elif job and job["state"] == "completed":
                                    pause_failed_goal_reconciliation(self.store, goal["id"], step["job_id"])
                                # Queued/running work retains its existing ownership.
                            else:
                                self.store.pause_blocked_goal_continuation(goal["id"], index, step["id"])
                    except Exception:
                        pass

    def _recover_one_goal(self, goal: dict) -> None:
        index = goal.get("current_step", -1)
        if not isinstance(index, int) or isinstance(index, bool):
            self.store.pause_invalid_goal_cursor(goal["id"], index)
            return
        if self.store.pause_invalid_goal_cursor(goal["id"], index):
            return
        steps = goal.get("steps") or []
        if not 0 <= index < len(steps):
            self.store.pause_invalid_goal_cursor(goal["id"], index)
            return
        current = steps[index]
        attempts = current.get("attempts")
        if (current.get("task_state") in {"failed", "cancelled"} and current.get("job_id")
                and isinstance(attempts, int) and not isinstance(attempts, bool) and attempts >= 3):
            # The previous owner may have crashed after settling its
            # final attempt but before recording the durable stop.
            # Reuse the exact-bound, idempotent stop transaction;
            # never dispatch or reset an uncertain terminal job.
            try:
                for child_id in self.store.pause_exhausted_goal_after_job(current["job_id"]):
                    child_cancel = self._cancel.get(child_id)
                    if child_cancel:
                        child_cancel.set()
            except Exception:
                try:
                    self.store.event(goal["id"], "goal_continuation_blocked",
                                     "Attempt-limit recovery could not be completed; review this goal before further work.")
                except Exception:
                    pass
            return
        if (current.get("task_state") == "failed" and current.get("job_id")
                and current.get("task_error") == "interrupted by process restart"):
            for child_id in self.store.pause_interrupted_goal_job(goal["id"], index, current["id"], current["job_id"]):
                child_cancel = self._cancel.get(child_id)
                if child_cancel:
                    child_cancel.set()
            return
        if current.get("task_state") in {"failed", "cancelled"} and current.get("job_id"):
            # A terminal job is never an active continuation. Preserve its
            # exact binding and require the existing owner-reviewed retry.
            for child_id in self.store.pause_terminal_goal_after_job(current["job_id"]):
                child_cancel = self._cancel.get(child_id)
                if child_cancel:
                    child_cancel.set()
            return
        if current.get("task_state") == "completed" and current.get("job_id"):
            goal = self.store.advance_goal_after_completed_job(current["job_id"]) or goal
        # A crash may land between an owner-approved failed-step reset
        # and creation of its replacement job. The saved prior job
        # distinguishes this from a first, untouched milestone.
        # Require another explicit Resume rather than dispatching a
        # retry from startup recovery.
        index = goal.get("current_step", -1)
        if not isinstance(index, int) or isinstance(index, bool):
            self.store.pause_invalid_goal_cursor(goal["id"], index)
            return
        steps = goal.get("steps") or []
        current = steps[index] if 0 <= index < len(steps) else None
        if current and current.get("state") == "pending" and not current.get("job_id"):
            try:
                if self.store.pause_interrupted_goal_start_after_restart(goal["id"], index):
                    return
            except Exception:
                # Never queue when an interrupted owner action could
                # not be resolved against its durable checkpoint.
                self.store.event(goal["id"], "goal_continuation_blocked",
                                 "Interrupted start could not be reviewed; owner action required.")
                return
        if (current and current.get("state") == "pending" and not current.get("job_id")
                and current.get("prior_job_ids")):
            try:
                self.store.pause_unqueued_goal_retry_after_restart(goal["id"], index)
            except Exception:
                try:
                    self.store.event(goal["id"], "goal_continuation_blocked",
                                     "Interrupted retry could not be paused; review this goal before further work.")
                except Exception:
                    pass
            return
        try:
            self._queue_goal_cursor_if_ready(goal)
        except Exception:
            # A changed policy must not turn into an unattended task
            # on a later restart after the policy changes again.
            self._pause_blocked_goal_cursor(goal)

    def goal_recovery_proposal(self, goal_id: str) -> dict:
        """Show the current exact failed-job checkpoint without a provider call."""
        from .goal_live_recovery import goal_recovery_worker
        goal = self.store.get_goal(goal_id)
        if not goal:
            raise KeyError("goal not found")
        cursor = goal["current_step"]
        if type(cursor) is not int or not 0 <= cursor < len(goal["steps"]):
            raise ValueError("goal milestone checkpoint is invalid")
        with goal_recovery_worker(self, goal_id, goal["steps"][cursor].get("job_id")):
            return self.store.goal_recovery_proposal(goal_id, cursor)

    def goal_execution_preview(self, goal_id: str) -> dict:
        """Inspect a saved goal checkpoint without creating work or granting authority."""
        goal = self.store.get_goal(goal_id)
        if not goal:
            raise KeyError("goal not found")
        index = goal["current_step"]
        steps = goal["steps"]
        step = steps[index] if isinstance(index, int) and 0 <= index < len(steps) else None
        request = goal.get("request_budget") or {}
        token = goal.get("token_budget") or {}
        allowance_exhausted = (isinstance(request.get("limit_count"), int)
                               and isinstance(request.get("used"), int)
                               and request["used"] >= request["limit_count"]) or (
                                   isinstance(token.get("limit_count"), int)
                                   and isinstance(token.get("reserved"), int)
                                   and token["reserved"] >= token["limit_count"])
        if goal["state"] in {"completed", "cancelled"}:
            next_action = "finished"
        elif step is None:
            next_action = "review_checkpoint"
        elif step.get("state") == "rejected":
            next_action = "revise_milestone"
        elif step.get("task_state") in {"failed", "cancelled"}:
            next_action = "review_failed_task"
        elif step.get("state") == "completed":
            next_action = "review_result"
        elif step.get("job_id"):
            next_action = "wait_for_task"
        elif allowance_exhausted:
            next_action = "review_exhausted_allowance"
        elif goal["state"] == "draft":
            next_action = "review_and_start"
        elif goal["state"] == "paused":
            next_action = "review_and_resume"
        else:
            next_action = "await_queue"
        workforce = None
        if goal.get("workforce_id") or goal.get("workforce_revision"):
            try:
                team = self._validated_goal_workforce(goal.get("workforce_id"), goal.get("workforce_revision"))
            except (KeyError, ValueError):
                next_action = "review_workforce_binding"
                team = None
            if team:
                workforce = {"id": goal["workforce_id"], "revision": goal["workforce_revision"],
                             "specialist_count": len(team["tasks"]),
                             "requested_tools": sorted({tool for member in team["tasks"]
                                                      for tool in member.get("allowed_tools") or []})}
        prior_evidence_issue = None
        # A completed goal's cursor remains on its final accepted milestone.
        # Include that final link when checking whether a historical
        # completion claim is still backed by the exact saved task result.
        valid_index = isinstance(index, int) and not isinstance(index, bool)
        evidence_end = index + 1 if valid_index and goal["state"] == "completed" else index
        if valid_index:
            bindings = self.store.goal_evidence_bindings(goal_id)
            if index < len(bindings) and bindings[index]["status"] == "upstream_review_required":
                evidence_end = max(evidence_end, index + 1)
            for binding in bindings[:evidence_end]:
                if binding["status"] != "current":
                    prior_evidence_issue = {"step_index": binding["step_index"],
                                            "status": binding["status"]}
                    break
        if prior_evidence_issue and goal["state"] != "cancelled":
            next_action = "review_checkpoint"
        recovery_notice = None
        if goal["state"] == "paused":
            for event in reversed(goal.get("history") or []):
                if not isinstance(event, dict):
                    continue
                if event.get("kind") == "goal_state_changed":
                    break
                if event.get("kind") in {"goal_start_interrupted", "goal_retry_interrupted",
                                          "goal_continuation_blocked"}:
                    recovery_notice = event["kind"]
                    break
        settings = self.settings_provider()
        if not isinstance(settings, Settings):
            raise RuntimeError("Current task policy is unavailable")
        from .goal_handoff_preview import goal_handoff_preview
        return {"goal_id": goal_id, "goal_state": goal["state"], "step_index": index,
                "step_id": step.get("id") if step else None,
                "step_state": step.get("state") if step else None,
                "job_id": step.get("job_id") if step else None,
                "next_action": next_action,
                "request_allowance": {"limit": request.get("limit_count"), "used": request.get("used")},
                "token_allowance": {"limit": token.get("limit_count"), "reserved": token.get("reserved"),
                                    "reported": token.get("reported"), "unreported": token.get("unreported")},
                "workforce": workforce,
                "recovery_notice": recovery_notice,
                "prior_evidence_issue": prior_evidence_issue, "handoff": goal_handoff_preview(self, goal),
                "runtime_mode": settings.mode,
                "paid_use_enabled_now": bool(goal.get("paid_authorized") and settings.allow_paid is True
                                             and settings.mode != "FREE"),
                "disclosure": "Read-only saved checkpoint. No task was created or executed. Current provider, tool, Guardian, budget and permission checks run again at execution; this preview is not approval or proof of completion."}

    def goal_action(self, goal_id: str, action: str, evidence: str = "", accepted_criteria: list[str] | None = None,
                    objective: str | None = None, acceptance_criteria: list[str] | None = None,
                    priority: str = "normal", request_limit: int = 20, token_limit: int = 100000,
                    paid_authorized: bool = False, workforce_id: str | None = None,
                    workforce_revision: str | None = None, step_index: int | None = None,
                    expected_step_id: str | None = None, expected_job_id: str | None = None,
                    revised_criterion: str | None = None, rejection_reason: str | None = None,
                    result_sha256: str | None = None, result_excerpt: str | None = None,
                    proposal_sha256: str | None = None, owner_note: str | None = None,
                    expected_current_step: int | None = None, expected_step_ids: list[str] | None = None,
                    ordered_future_step_ids: list[str] | None = None,
                    before_step_id: str | None = None, dependency_id: str | None = None,
                    expected_dependencies: list[str] | None = None, expected_criterion_id: str | None = None,
                    check_pointer: str | None = None, check_expected_json: str | None = None,
                    target_step_id: str | None = None, _expected_resume_policy: str | None = None,
                    _expected_resume_plan: str | None = None, _expected_initial_start: bool = False) -> dict:
        """Control goal milestones through the existing durable queue and current policy."""
        if not isinstance(goal_id, str) or not goal_id or len(goal_id) > 64:
            raise ValueError("goal identifier is invalid")
        goal = self.store.get_goal(goal_id)
        if not goal:
            raise KeyError("goal not found")
        if action in {"preview_empty_result", "reject_empty_result"}:
            from .goal_empty_result_review import empty_result_review
            return empty_result_review(self, goal_id, action, step_index, expected_step_id,
                                       expected_job_id, proposal_sha256)
        if action in {"preview_resume", "reviewed_resume", "preview_start", "reviewed_start"}:
            from .goal_reviewed_resume import reviewed_goal_resume
            return reviewed_goal_resume(self, goal_id, action, proposal_sha256)
        if action == "prepare_reviewed_retry":
            if (goal["state"] != "paused" or type(step_index) is not int or step_index != goal["current_step"]
                    or not isinstance(proposal_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", proposal_sha256)):
                raise ValueError("Pause the goal and review the exact failed milestone first.")
            current = goal["steps"][step_index]
            from .goal_live_recovery import goal_recovery_worker
            with self._goal_activation_lock, goal_recovery_worker(self, goal_id, current.get("job_id")):
                prepared = self.store.reset_goal_step(goal_id, step_index, expected_review_sha256=proposal_sha256)
            return {"goal": prepared, "task_id": None, "continued": False}
        if action in {"preview_successor", "create_successor"}:
            from .goal_successor import successor_request
            return successor_request(self, goal_id, action, request_limit, token_limit, owner_note, proposal_sha256)
        if action == "modify":
            self._validated_goal_workforce(workforce_id, workforce_revision)
            updated = self.store.modify_goal_draft(goal_id, objective or "", acceptance_criteria or [], priority, request_limit, token_limit, paid_authorized, workforce_id, workforce_revision)
            return {"goal": updated, "task_id": None, "continued": False}
        if action in {"start", "resume"}:
            with self._goal_activation_lock:
                goal = self.store.get_goal(goal_id)
                if not goal:
                    raise KeyError("goal not found")
                if goal["state"] not in {"draft", "paused", "active"}:
                    raise ValueError("goal cannot be started in its current state")
                cursor = goal.get("current_step")
                if (not isinstance(cursor, int) or isinstance(cursor, bool)
                        or not isinstance(goal.get("steps"), list)
                        or not 0 <= cursor < len(goal["steps"])
                        or not isinstance(goal["steps"][cursor], dict)):
                    raise ValueError("goal milestone checkpoint is invalid; owner review required")
                if goal["steps"][goal["current_step"]].get("state") == "rejected":
                    raise ValueError("rejected milestone requires an owner-reviewed revision before resuming")
                current = goal["steps"][goal["current_step"]]
                existing = self.store.job(current["job_id"]) if current.get("job_id") else None
                failed_step_before_reset = None
                prepared_retry_step = None
                if existing and existing["state"] in {"failed", "cancelled"}:
                    from .goal_live_recovery import goal_recovery_worker
                    # Keep a paused goal paused, and its failed job bound, if the
                    # durable retry cap or unsettled specialist tree blocks reset.
                    failed_step_before_reset = current
                    with goal_recovery_worker(self, goal_id, existing["id"]):
                        goal = self.store.reset_goal_step(goal_id, goal["current_step"])
                    prepared_retry_step = goal["steps"][goal["current_step"]]
                previous_state = goal["state"]
                activation_checkpoint = None
                try:
                    if goal["state"] != "active":
                        goal = self.store.set_goal_state(goal_id, "active", record_start_intent=True)
                        activation_checkpoint = (goal["current_step"],
                                                 goal["steps"][goal["current_step"]]["id"], goal["updated"])
                    current = goal["steps"][goal["current_step"]]
                    existing = self.store.job(current["job_id"]) if current.get("job_id") else None
                    if existing and existing["state"] in {"queued", "running"}:
                        self.start(); self._wake.set()
                        return {"goal": goal, "task_id": existing["id"], "continued": False}
                    if existing and existing["state"] == "completed":
                        goal = self.store.advance_goal_after_completed_job(existing["id"]) or goal
                        task_id = self._queue_goal_cursor_if_ready(goal)
                        if task_id:
                            return {"goal": self.store.get_goal(goal_id), "task_id": task_id, "continued": True}
                        saved = self.store.get_goal(goal_id)
                        return {"goal": saved, "task_id": existing["id"], "continued": False,
                                "awaiting_review": saved["state"] != "completed"}
                    task_id = (self._queue_goal_step(goal, expected_resume_policy=_expected_resume_policy,
                                                    expected_resume_plan=_expected_resume_plan,
                                                    expected_initial_start=_expected_initial_start)
                               if _expected_resume_policy else self._queue_goal_step(goal))
                    return {"goal": self.store.get_goal(goal_id), "task_id": task_id, "continued": True}
                except Exception:
                    if failed_step_before_reset is not None and prepared_retry_step is not None:
                        self.store.restore_goal_failed_retry(goal_id, goal["current_step"],
                                                             failed_step_before_reset, prepared_retry_step)
                    elif activation_checkpoint is not None:
                        step_index, step_id, activated_at = activation_checkpoint
                        self.store.restore_unqueued_goal_activation(
                            goal_id, previous_state, step_index, step_id, activated_at)
                    raise
        if action == "pause":
            updated, cancelled = self.store.stop_goal(goal_id, "paused")
            for job_id in cancelled:
                event = self._cancel.get(job_id)
                if event:
                    event.set()
            self._wake.set()
            return {"goal": updated}
        if action == "cancel":
            updated, cancelled = self.store.stop_goal(goal_id, "cancelled")
            for job_id in cancelled:
                event = self._cancel.get(job_id)
                if event:
                    event.set()
            self._wake.set()
            return {"goal": updated}
        if action in {"accept_verified", "accept_reviewed_tree"}:
            if isinstance(step_index, bool) or not isinstance(step_index, int):
                raise ValueError("milestone index is required for evidence review")
            if any(value is None for value in (expected_step_id, expected_job_id, result_sha256, result_excerpt)):
                raise ValueError("exact result binding is required for verified acceptance")
            if action == "accept_reviewed_tree" and (not isinstance(proposal_sha256, str)
                    or not re.fullmatch(r"[0-9a-f]{64}", proposal_sha256)):
                raise ValueError("exact specialist tree review is required")
            goal = self.store.accept_goal_step(goal_id, step_index, evidence, accepted_criteria or [],
                expected_step_id=expected_step_id, expected_job_id=expected_job_id,
                result_sha256=result_sha256, result_excerpt=result_excerpt,
                _reviewed_tree_sha256=proposal_sha256 if action == "accept_reviewed_tree" else None)
            try:
                task_id = self._queue_goal_cursor_if_ready(goal)
            except Exception:
                self._pause_blocked_goal_cursor(goal)
                saved = self.store.get_goal(goal_id)
                linked = saved["steps"][saved["current_step"]].get("job_id")
                return {"goal": saved, "task_id": linked, "continued": bool(linked),
                        "continuation_blocked": not bool(linked)}
            return {"goal": self.store.get_goal(goal_id), "task_id": task_id, "continued": bool(task_id)}
        if action == "rebind_legacy":
            goal = self.store.rebind_legacy_goal_step(goal_id, step_index, expected_step_id,
                expected_job_id, result_sha256, result_excerpt)
            return {"goal": goal, "task_id": None, "continued": False}
        if action == "preview_future_revision":
            review = self.store.goal_future_revision_review(goal_id, step_index, expected_step_id,
                                                            revised_criterion, owner_note)
            return {"review": review}
        if action == "save_future_revision":
            if not isinstance(proposal_sha256, str) or not isinstance(owner_note, str):
                raise ValueError("an exact future revision review is required")
            goal = self.store.replan_goal_step(goal_id, step_index, expected_step_id, None, revised_criterion,
                                               review_sha256=proposal_sha256, owner_note=owner_note)
            return {"goal": goal, "task_id": None, "continued": False}
        if action == "replan":
            goal = self.store.replan_goal_step(goal_id, step_index, expected_step_id,
                                               expected_job_id, revised_criterion)
            return {"goal": goal, "task_id": None, "continued": False}
        if action in {"configure_json_check", "configure_json_document_check", "configure_json_range_check", "configure_text_check"}:
            goal = self.store.configure_goal_json_check(goal_id, step_index, expected_step_id,
                expected_criterion_id, check_pointer, check_expected_json,
                structured=action == "configure_json_document_check",
                numeric_range=action == "configure_json_range_check", literal_text=action == "configure_text_check")
            return {"goal": goal, "task_id": None, "continued": False}
        if action == "remove_future":
            goal = self.store.remove_goal_future_milestone(goal_id, expected_current_step,
                expected_step_ids, target_step_id, owner_note)
            return {"goal": goal, "task_id": None, "continued": False}
        if action == "restore_future":
            goal = self.store.restore_goal_future_milestone(goal_id, expected_current_step,
                expected_step_ids, target_step_id)
            return {"goal": goal, "task_id": None, "continued": False}
        if action == "reorder_future":
            goal = self.store.reorder_goal_future(goal_id, expected_current_step,
                                                  expected_step_ids, ordered_future_step_ids)
            return {"goal": goal, "task_id": None, "continued": False}
        if action == "insert_prerequisite":
            current = (goal["steps"][goal["current_step"]]
                       if 0 <= goal["current_step"] < len(goal["steps"]) else None)
            if current and current["id"] == before_step_id and current.get("job_id"):
                from .goal_live_recovery import goal_recovery_worker
                with goal_recovery_worker(self, goal_id, current["job_id"]):
                    goal = self.store.insert_goal_prerequisite(goal_id, expected_current_step,
                        expected_step_ids, before_step_id, revised_criterion, current["job_id"])
            else:
                goal = self.store.insert_goal_prerequisite(goal_id, expected_current_step,
                    expected_step_ids, before_step_id, revised_criterion)
            return {"goal": goal, "task_id": None, "continued": False}
        if action == "remove_dependency":
            from .goal_plan_fence import goal_dependency_edit_fence
            with goal_dependency_edit_fence(self, goal_id):
                goal = self.store.remove_goal_dependency(goal_id, expected_current_step, expected_step_ids,
                                                         before_step_id, expected_dependencies, dependency_id)
            return {"goal": goal, "task_id": None, "continued": False}
        if action == "review_recovery":
            from .goal_live_recovery import goal_recovery_worker
            with goal_recovery_worker(self, goal_id, expected_job_id):
                goal = self.store.review_goal_recovery(goal_id, step_index, expected_step_id,
                                                       expected_job_id, proposal_sha256, owner_note)
            return {"goal": goal, "task_id": None, "continued": False}
        if action == "reject":
            goal = self.store.reject_goal_step(goal_id, step_index, expected_step_id,
                                               expected_job_id, rejection_reason)
            return {"goal": goal, "task_id": None, "continued": False}
        raise ValueError("goal action must be supported. Verified acceptance requires exact result binding")

    def schedules(self) -> list[dict]:
        """Return bounded local schedule controls without exposing full prompts."""
        rows = self.store.schedules()
        result = []
        for row in rows:
            prompt = row.pop("prompt")
            result.append({**row, "enabled": bool(row["enabled"]), "prompt_preview": prompt[:300], "prompt_length": len(prompt)})
        return result

    def schedule_action(self, schedule_id: str, action: str) -> dict:
        if not isinstance(schedule_id, str) or not schedule_id or len(schedule_id) > 64 or any(char not in "0123456789abcdef-" for char in schedule_id):
            raise ValueError("schedule identifier is invalid")
        row = self.store.schedule(schedule_id)
        if row is None:
            raise KeyError("schedule not found")
        if action == "pause":
            changed = self.store.set_schedule_enabled(schedule_id, False)
            state = "paused"
        elif action == "resume":
            if row["enabled"]:
                return {"schedule_id": schedule_id, "state": "enabled", "changed": False}
            kind, next_due, _recurrence = _parse_schedule(row["schedule"])
            if kind == "once" and next_due <= time.time():
                raise ValueError("this one-time schedule has elapsed; create a new schedule instead")
            if row.get("workflow_id"):
                self._scheduled_workflow_policy(schedule_id, row["workflow_id"])
            else:
                self._scheduled_task_policy(schedule_id)
            changed = self.store.set_schedule_enabled(schedule_id, True, next_due)
            state = "enabled"
            self.start()
        elif action == "delete":
            changed = self.store.delete_schedule(schedule_id)
            state = "deleted"
        else:
            raise ValueError("schedule action must be pause, resume or delete")
        self._wake.set()
        return {"schedule_id": schedule_id, "state": state, "changed": changed}

    def enqueue(self, prompt: str, parent_job_id: str | None = None, deadline_seconds: float | None = None, *, delegation_role: str | None = None, require_running_parent: bool = False, start_worker: bool = True, specialist_policy: dict | None = None) -> str:
        deadline = time.time() + deadline_seconds if deadline_seconds else None
        policy = _task_policy(self.settings_provider()) if not parent_job_id else None
        if parent_job_id:
            parent = self.store.job(parent_job_id)
            if not parent or not parent.get("policy_json"):
                raise ValueError("Parent task policy is unavailable")
            policy = json.loads(parent["policy_json"])
            if not isinstance(policy, dict) or not isinstance(policy.get("settings_binding"), dict):
                raise ValueError("Parent task policy is unavailable")
        if specialist_policy is not None:
            if not parent_job_id or "swarm_tasks" not in policy:
                raise ValueError("specialist policy requires a swarm parent")
            if (not isinstance(specialist_policy, dict) or set(specialist_policy) - {
                    "specialist_tools", "specialist_model", "specialist_connection_id", "agent_id",
                    "workforce_id", "workforce_name", "workforce_revision"}):
                raise ValueError("Invalid specialist policy")
            policy.update(specialist_policy)
            policy.pop("swarm_tasks", None)
            # Goal ownership binds exactly one root job to one criterion.
            # Delegated specialists share its allowance and Workforce
            # revision, but must not inherit the root's claim token: claim_job
            # correctly rejects any different job ID for that binding.
            policy.pop("goal_id", None)
            policy.pop("goal_step_id", None)
        elif parent_job_id:
            # Only the explicitly reviewed first-level specialists receive notes.
            policy.pop("reviewed_workforce_knowledge", None)
        ident = self.store.create_job(prompt, parent_job_id=parent_job_id, deadline=deadline, policy=policy, delegation_role=delegation_role, require_running_parent=require_running_parent)
        if start_worker:
            self.start(); self._wake.set()
        return ident

    def delegate(self, parent_job_id: str, tasks: list[dict[str, str]], *, start_worker: bool = True) -> list[str]:
        """Create isolated child jobs; all execute through the same OMNI-X runtime."""
        children = []
        for item in tasks:
            child = self.enqueue(item["prompt"], parent_job_id=parent_job_id, delegation_role=item.get("role", "generalist"), start_worker=start_worker)
            children.append(child)
        return children

    @staticmethod
    def _validate_specialists(tasks, shared_context):
        if not isinstance(tasks, list) or not 1 <= len(tasks) <= 3:
            raise ValueError("one to three specialist tasks are required")
        assignments = set()
        agent_ids = set()
        for item in tasks:
            if not isinstance(item, dict) or set(item) - {"role", "prompt", "model", "allowed_tools", "connection_id", "agent_id", "workforce_id", "workforce_name", "workforce_revision"}:
                raise ValueError("invalid specialist task")
            if not isinstance(item.get("prompt"), str) or not item["prompt"].strip() or len(item["prompt"]) > 10000:
                raise ValueError("specialist prompt must contain 1 to 10000 characters")
            if not isinstance(item.get("role"), str) or not item["role"].strip() or len(item["role"]) > 100:
                raise ValueError("specialist role must contain 1 to 100 characters")
            model = item.get("model")
            if model is not None and (not isinstance(model, str) or not model.strip() or len(model) > 200):
                raise ValueError("invalid specialist model")
            tools = item.get("allowed_tools")
            if tools is not None and (not isinstance(tools, list) or len(tools) > 4 or any(not isinstance(tool, str) or tool not in {"read_file", "list_directory", "search_text", "write_file"} for tool in tools) or len(set(tools)) != len(tools)):
                raise ValueError("invalid specialist tool permissions")
            connection_id = item.get("connection_id")
            if connection_id is not None:
                if not isinstance(connection_id, str) or not connection_id or len(connection_id) > 64 or any(c not in "0123456789abcdef-" for c in connection_id):
                    raise ValueError("invalid external specialist connection")
                if not model or tools:
                    raise ValueError("external specialists require a target model and cannot receive local tools")
                if len(item["prompt"]) > 8000:
                    raise ValueError("external specialist prompt exceeds 8000 characters")
            agent_id = item.get("agent_id")
            if agent_id is not None:
                try:
                    if str(uuid.UUID(agent_id)) != agent_id:
                        raise ValueError
                except (ValueError, TypeError, AttributeError) as exc:
                    raise ValueError("invalid Workforce agent identity") from exc
                if agent_id in agent_ids:
                    raise ValueError("Workforce agent identities must be unique")
                agent_ids.add(agent_id)
            workforce_id, workforce_name, workforce_revision = (item.get(key) for key in ("workforce_id", "workforce_name", "workforce_revision"))
            workforce_values = (workforce_id, workforce_name, workforce_revision)
            if any(value is not None for value in workforce_values) and (
                not isinstance(workforce_id, str) or not isinstance(workforce_name, str)
                or not isinstance(workforce_revision, str) or len(workforce_id) != 36
                or len(workforce_name) > 100 or len(workforce_revision) != 64
                or any(char not in "0123456789abcdef" for char in workforce_revision)
            ):
                raise ValueError("invalid pinned Workforce attribution")
            if workforce_id is not None:
                try:
                    if str(uuid.UUID(workforce_id)) != workforce_id:
                        raise ValueError
                except (ValueError, TypeError, AttributeError) as exc:
                    raise ValueError("invalid pinned Workforce attribution") from exc
            # Identical assignments with the same execution target duplicate
            # inference and allowance use without adding an independent view.
            # Different target/model/role or prompt remains valid for explicit
            # comparison and review workflows.
            assignment = (
                item["role"].strip().casefold(), item["prompt"].strip(), model,
                connection_id, tuple(sorted(tools or [])),
            )
            if assignment in assignments:
                raise ValueError("duplicate specialist assignment; vary the role, prompt or model to justify another agent")
            assignments.add(assignment)
        if not isinstance(shared_context, str) or len(shared_context) > 4000:
            raise ValueError("shared context must be at most 4000 characters")
        if shared_context.strip() and any(len(f"Shared task context (user supplied):\n{shared_context.strip()}\n\nSpecialist assignment:\n{item['prompt']}") > (8000 if item.get("connection_id") else 10000) for item in tasks):
            raise ValueError("shared context and assignment exceed the specialist limit")

    def _validate_workforce(self, name, tasks, shared_context):
        if not isinstance(name, str) or not name.strip() or len(name) > 100:
            raise ValueError("workforce name must contain 1 to 100 characters")
        self._validate_specialists(tasks, shared_context)
        settings = self.settings_provider()
        _settings_binding(settings)
        for item in tasks:
            if item.get("connection_id"):
                self._external_specialist_connection(item["connection_id"])
            elif item.get("model") and (settings.provider != "omniroute" or item["model"] not in settings.free_models):
                raise ValueError("specialist model must be a configured free OmniRoute model")
    def save_workforce(self, name, tasks, shared_context=""):
        self._validate_workforce(name, tasks, shared_context)
        return self.store.save_workforce(name.strip(), tasks, shared_context)

    def update_workforce(self, ident, name, tasks, shared_context, expected_revision, learning_proposal_id=None):
        if not isinstance(ident, str) or not ident or len(ident) > 64 or any(c not in "0123456789abcdef-" for c in ident):
            raise ValueError("invalid team identifier")
        if not isinstance(expected_revision, str) or len(expected_revision) != 64 or any(c not in "0123456789abcdef" for c in expected_revision):
            raise ValueError("invalid team revision")
        self._validate_workforce(name, tasks, shared_context)
        if learning_proposal_id is not None:
            if not isinstance(learning_proposal_id, str) or len(learning_proposal_id) > 100:
                raise ValueError("invalid learning proposal reference")
            improvement = self.store.workforce_improvement_proposal(learning_proposal_id)
            if improvement:
                if improvement.get("state") != "approved" or improvement.get("workforce_id") != ident or improvement.get("source_revision") != expected_revision:
                    raise ValueError("improvement proposal belongs to a different or stale Workforce revision")
                if not any(item.get("agent_id") == improvement.get("agent_id") and item.get("role") == improvement.get("agent_role")
                           and item.get("prompt") == improvement.get("proposed_instruction") for item in tasks):
                    raise ValueError("approved proposal must be applied to its exact saved agent")
                self.store.update_workforce(ident, name.strip(), tasks, shared_context, expected_revision, learning_proposal_id)
                return
            review = self.store.task_learning(learning_proposal_id)
            if not review or review.get("state") != "approved" or not review.get("instruction_proposal"):
                raise ValueError("only an approved instruction proposal can be linked to a Workforce revision")
            provenance = review.get("evidence", {}).get("workforce") if isinstance(review.get("evidence"), dict) else None
            if not isinstance(provenance, dict) or not all(isinstance(provenance.get(key), str) and provenance[key]
                    for key in ("agent_id", "workforce_id", "workforce_revision")):
                raise ValueError("learning proposal has no saved Workforce source binding; review a task from the target agent")
            if provenance["workforce_id"] != ident or provenance["workforce_revision"] != expected_revision:
                raise ValueError("learning proposal belongs to a different or stale Workforce revision")
            if not any(item.get("agent_id") == provenance["agent_id"] and item.get("role") == review.get("agent_role")
                       and item.get("prompt") == review.get("instruction_proposal") for item in tasks):
                raise ValueError("approved proposal must be applied to its exact saved agent")
        self.store.update_workforce(ident, name.strip(), tasks, shared_context, expected_revision, learning_proposal_id)

    def restore_workforce(self, ident: str, version_revision: str, expected_revision: str,
                          rollback_proposal_id: str | None = None,
                          rollback_review_sha256: str | None = None, rollback_requested: bool = False) -> dict:
        if not isinstance(version_revision, str) or len(version_revision) != 64 or any(c not in "0123456789abcdef" for c in version_revision):
            raise ValueError("invalid Workforce history revision")
        history = self.store.workforce_history(ident)
        version = next((item for item in history["versions"] if item["revision"] == version_revision), None)
        if not version:
            raise ValueError("Workforce history revision is unavailable")
        tasks, context, name = version.get("tasks"), version.get("shared_context"), version.get("name")
        self._validate_workforce(name, tasks, context)
        self.store.update_workforce(ident, name, tasks, context, expected_revision,
            rollback_applied_proposals=True, rollback_proposal_id=rollback_proposal_id,
            rollback_review_sha256=rollback_review_sha256,
            rollback_source_revision=version_revision, rollback_requested=rollback_requested)
        return next(item for item in self.store.workforce() if item["id"] == ident)

    def _external_specialist_connection(self, ident: str) -> dict:
        from .external_chat_agent import connection_for_binding
        record = connection_for_binding(self.store, ident)
        if record.get("execution_policy", "strict-free") != "external-delegation" or "delegate" not in record.get("permissions", []):
            raise ValueError("external specialist delegation is not authorised")
        return record

    def start_swarm(self, tasks: list[dict[str, str]], request_limit: int, token_limit: int = 100000, shared_context: str = "", external_allowed: bool = False, workforce_id: str | None = None, workforce_revision: str | None = None, knowledge: dict | None = None) -> str:
        """Queue a free-mode specialist group with one shared provider-attempt allowance."""
        self._validate_specialists(tasks, shared_context)
        settings = self.settings_provider()
        binding = _settings_binding(settings)
        team = None
        if workforce_id is not None or workforce_revision is not None:
            if not isinstance(workforce_id, str) or not isinstance(workforce_revision, str) or len(workforce_id) != 36 or len(workforce_revision) != 64:
                raise ValueError("saved Workforce identity is invalid")
            team = next((item for item in self.store.workforce() if item["id"] == workforce_id), None)
            if not team or team["revision"] != workforce_revision:
                raise ValueError("saved Workforce changed; reload the team before starting it")
            def comparable(items):
                return [{"role": item.get("role"), "prompt": item.get("prompt"), "model": item.get("model"),
                         "connection_id": item.get("connection_id"), "allowed_tools": item.get("allowed_tools") or [],
                         "agent_id": item.get("agent_id")} for item in items]
            if team["shared_context"] != shared_context or comparable(team["tasks"]) != comparable(tasks):
                raise ValueError("Workforce editor differs from the saved team; save or reload it before attributing experience")
        if type(external_allowed) is not bool:
            raise ValueError("external delegation opt-in must be a boolean")
        if knowledge is not None:
            from .workforce_knowledge import checked_knowledge, knowledge_route, read_knowledge
            checked_knowledge(knowledge)
            if external_allowed or any(item.get("connection_id") for item in tasks):
                raise ValueError("Reviewed Brain notes cannot be shared with external specialist connections")
            if any(item.get("model") for item in tasks):
                raise ValueError("Reviewed Brain notes require the configured provider model without specialist overrides")
            if knowledge["route"] != knowledge_route(settings):
                raise ValueError("The configured provider changed; review the Brain notes again")
            read_knowledge(knowledge)
        if any(item.get("connection_id") for item in tasks):
            if not external_allowed:
                raise ValueError("external delegation requires explicit opt-in")
            from .config import load_settings
            from .external_agent import _require_delegation_mode
            _require_delegation_mode(load_settings)
        for item in tasks:
            if item.get("connection_id"):
                self._external_specialist_connection(item["connection_id"])
            elif item.get("model") and (settings.provider != "omniroute" or item["model"] not in settings.free_models):
                raise ValueError("specialist model must be a configured free OmniRoute model")
        if team:
            tasks = [{**item, "workforce_id": workforce_id, "workforce_name": team["name"],
                      "workforce_revision": workforce_revision} for item in tasks]
        if isinstance(request_limit, bool) or not isinstance(request_limit, int) or not 1 <= request_limit <= 100:
            raise ValueError("request limit must be between 1 and 100")
        if isinstance(token_limit, bool) or not isinstance(token_limit, int) or not 1 <= token_limit <= 10_000_000:
            raise ValueError("token allowance must be between 1 and 10000000")
        if shared_context.strip():
            tasks = [{**item, "prompt": f"Shared task context (user supplied):\n{shared_context.strip()}\n\nSpecialist assignment:\n{item['prompt']}"} for item in tasks]
            if any(len(item["prompt"]) > 10000 for item in tasks):
                raise ValueError("shared context and assignment exceed 10000 characters")
        job_id = self.store.create_swarm_job(tasks, request_limit, token_limit, settings.tool_policy,
            external_allowed=external_allowed, settings_binding=binding, knowledge=knowledge)
        self.start(); self._wake.set()
        return job_id

    def swarm_status(self, job_id: str) -> dict:
        job = self.store.job(job_id)
        if not job or job.get("parent_job_id"):
            raise ValueError("swarm not found")
        policy = json.loads(job.get("policy_json") or "{}")
        if not policy.get("swarm_tasks") or not policy.get("request_budget_id"):
            raise ValueError("swarm not found")
        return {"job": job, "budget": self.store.request_budget(policy["request_budget_id"]),
                "token_budget": self.store.token_budget(policy["request_budget_id"]),
                "children": self.store.delegations(job_id)}

    def aggregate(self, parent_job_id: str) -> dict:
        """Commit a parent result only after every child reaches a terminal state."""
        rows = self.store.delegations(parent_job_id)
        if not rows:
            raise ValueError("parent has no delegated children")
        parent = self.store.job(parent_job_id)
        if not parent:
            raise ValueError("parent job not found")
        if parent["state"] == "cancelled":
            return {"state": "cancelled", "children": rows}
        if any(row["state"] in {"running"} for row in rows):
            return {"state": "running", "children": rows}
        failed = [row for row in rows if row["state"] != "completed"]
        state = "failed" if failed else "completed"
        payload = {"children": [{"role": row["role"], "state": row["state"], "result": row["result"], "error": row["error"]} for row in rows]}
        if not self.store.finish_job(parent_job_id, state, result=json.dumps(payload, sort_keys=True), error=("child failure" if failed else None)):
            parent = self.store.job(parent_job_id)
            if not parent:
                raise ValueError("parent job not found")
            return {"state": parent["state"], **payload}
        return {"state": state, **payload}

    def cancel(self, job_id: str) -> bool:
        event = self._cancel.get(job_id)
        if event:
            event.set()
        cancelled = self.store.cancel_job(job_id)
        for ident in cancelled:
            self._cancel.setdefault(ident, threading.Event()).set()
        if cancelled:
            self._reconcile_goal_descendant(job_id)
        self._wake.set()
        return job_id in cancelled

    def status(self, job_id: str | None = None) -> dict | list[dict] | None:
        return self.store.job(job_id) if job_id else self.store.jobs()

    def _saved_workflow(self, workflow_id: str) -> dict:
        definition = next((item for item in self.store.workflows() if item["id"] == workflow_id), None)
        if not definition:
            raise KeyError("workflow not found")
        return definition

    def _workflow_execution_policy(self, workflow_id: str, definition: dict, saved: dict | None = None) -> dict:
        revision = hashlib.sha256(json.dumps(definition["definition"], sort_keys=True, ensure_ascii=False,
                                             separators=(",", ":")).encode("utf-8")).hexdigest()
        if saved is None:
            policy = _task_policy(self.settings_provider())
        else:
            if saved.get("workflow_id") != workflow_id or saved.get("workflow_revision") != revision:
                raise RuntimeError("Workflow changed; review and start it again")
            effective = self._job_settings({"policy_json": json.dumps(saved)})
            policy = _task_policy(effective)
        return {**policy, "workflow_id": workflow_id, "workflow_revision": revision}

    def _scheduled_workflow_policy(self, schedule_id: str, workflow_id: str) -> dict:
        saved = self.store.scheduled_task_policy(schedule_id)
        if saved is None:
            raise RuntimeError("Schedule settings binding unavailable; create a new schedule")
        return self._workflow_execution_policy(workflow_id, self._saved_workflow(workflow_id), saved)

    def start_workflow(self, workflow_id: str, *, run_id: str | None = None, execution_policy: dict | None = None) -> str:
        definition = self._saved_workflow(workflow_id)
        policy = self._workflow_execution_policy(workflow_id, definition, execution_policy)
        run_id = run_id or self.store.start_workflow_run(workflow_id)
        cancel = threading.Event()
        self._workflow_cancel[run_id] = cancel
        self._pool.submit(self._run_workflow_background, workflow_id, run_id, cancel, policy)
        self._wake.set()
        return run_id

    def cancel_workflow(self, run_id: str) -> None:
        event = self._workflow_cancel.get(run_id)
        row = next((item for item in self.store.workflow_runs() if item["id"] == run_id), None)
        if not row or row["state"] != "running":
            raise KeyError("workflow run is not active")
        if event:
            event.set()
        self.store.finish_workflow_run(run_id, "cancelled", error="cancelled by user")
        self._wake.set()

    def _run_workflow_background(self, workflow_id: str, run_id: str, cancel: threading.Event, policy: dict) -> None:
        try:
            self.run_workflow(workflow_id, cancel=cancel, run_id=run_id, execution_policy=policy)
        except Exception:
            pass
        finally:
            self._workflow_cancel.pop(run_id, None)
            self._wake.set()

    @staticmethod
    def _workflow_steps(definition: dict) -> list[WorkflowStep]:
        from .workflow import WorkflowError, WorkflowStep

        steps = []
        nodes = definition.get("nodes")
        if not isinstance(nodes, list) or len(nodes) > 100:
            raise ValueError("workflow nodes are invalid")
        for item in nodes:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                raise WorkflowError("workflow node is invalid")
            if not item["id"] or len(item["id"]) > 100 or not isinstance(item.get("payload", {}), dict):
                raise ValueError("workflow node is invalid")
            if not isinstance(item.get("action", "agent"), str):
                raise ValueError("workflow action is invalid")
            dependencies = item.get("depends_on", [])
            if not isinstance(dependencies, list) or any(not isinstance(dep, str) for dep in dependencies):
                raise ValueError("workflow dependencies are invalid")
            payload = dict(item.get("payload") or {})
            if item.get("action") == "agent":
                payload.setdefault("prompt", item.get("prompt", item["id"]))
            try:
                retries = int(item.get("retries", 0))
                timeout = float(item.get("timeout_seconds", 30))
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("workflow step policy is invalid") from exc
            steps.append(WorkflowStep(id=item["id"], action=item.get("action", "agent"), payload=payload,
                                      depends_on=tuple(dependencies), retries=retries, timeout_seconds=timeout))
        return steps

    def skill_draft_from_workflow(self, workflow_id: str) -> dict:
        """Stage a disabled-skill candidate from repeated local workflow success.

        This never writes a skill or copies run results. The owner must review
        and separately approve creation through SkillsManager.
        """
        from .workflow import WorkflowRunner

        source = self.store.workflow_skill_candidate(workflow_id)
        steps = self._workflow_steps(source["definition"])
        if not 1 <= len(steps) <= 8 or any(step.action not in {"agent", "text"} for step in steps):
            raise ValueError("skill candidates support one to eight native agent or text steps only")
        stages = WorkflowRunner.plan(steps)
        if any(len(stage) != 1 for stage in stages):
            raise ValueError("parallel workflow branches cannot be represented as a skill candidate")
        ordered = [next(step for step in steps if step.id == ident) for stage in stages for ident in stage]
        lines = ["# Candidate procedure", "", "Review and adapt this procedure to the new task. Its prior runs do not prove quality or permission for new actions.", ""]
        for index, step in enumerate(ordered, 1):
            predecessor = ordered[index - 2].id if index > 1 else None
            if step.depends_on != ((predecessor,) if predecessor else ()) or step.retries:
                raise ValueError("skill candidate requires a single linear procedure without hidden retries")
            if step.action == "agent":
                if set(step.payload) != {"prompt"}:
                    raise ValueError("workflow agent settings cannot be represented as a skill candidate")
                instruction = step.payload.get("prompt")
                if (not isinstance(instruction, str) or not instruction.strip() or len(instruction) > 1500
                        or _LEARNING_SECRET_MARKERS.search(instruction)
                        or re.search(r"\b[\w.%+-]+@[\w.-]+\.[A-Za-z]{2,}\b", instruction)):
                    raise ValueError("workflow instruction contains sensitive or oversized content; prepare the skill manually")
                lines.extend([f"## Step {index}: {step.id}", instruction.strip(), ""])
            else:
                operation = step.payload.get("operation")
                if (operation not in {"trim", "uppercase", "lowercase"} or not predecessor
                        or set(step.payload) != {"operation", "source_step"}
                        or step.payload.get("source_step") != predecessor):
                    raise ValueError("workflow text transform is not suitable for an automatic skill candidate")
                lines.extend([f"## Step {index}: {step.id}", f"Apply the {operation} text transform to the preceding step output.", ""])
        instructions = "\n".join(lines)
        if len(instructions) > 12_000:
            raise ValueError("skill candidate exceeds its size limit")
        clean_name = re.sub(r"[^a-z0-9]+", "-", source["name"].lower()).strip("-")[:40].strip("-") or "workflow"
        description = f"Candidate from saved workflow {workflow_id[:8]} after three completed runs"
        return {"name": f"{clean_name}-{workflow_id[:8]}", "description": description,
                "instructions": instructions, "source_workflow_sha256": source["sha256"],
                "source_outcome_sha256": source["outcome_sha256"],
                "completed_runs": source["completed_runs"],
                "duration_samples": source["duration_samples"], "average_duration_seconds": source["average_duration_seconds"],
                "disclosure": f"Three revision-bound local runs completed. Duration available for {source['duration_samples']} of 3 runs"
                + (f" (average {source['average_duration_seconds']} seconds)" if source['average_duration_seconds'] is not None else "")
                + ". Runtime duration does not establish quality. Draft remains disabled and requires separate creation and enable approvals."}

    def verify_workflow_skill_candidate(self, workflow_id: str, source_sha256: str, outcome_sha256: str,
                                        name: str, description: str, instructions: str) -> None:
        """Recheck the exact reviewed workflow candidate before a disabled draft write."""
        if not isinstance(source_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", source_sha256):
            raise ValueError("workflow candidate source digest is invalid")
        if not isinstance(outcome_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", outcome_sha256):
            raise ValueError("workflow candidate outcome digest is invalid")
        candidate = self.skill_draft_from_workflow(workflow_id)
        if (candidate["source_workflow_sha256"] != source_sha256
                or candidate["source_outcome_sha256"] != outcome_sha256
                or candidate["name"] != name or candidate["description"] != description
                or candidate["instructions"] != instructions):
            raise ValueError("workflow candidate changed; reload it or create an independent manual draft")

    def skill_draft_from_workforce(self, workforce_id: str, agent_id: str, revision: str) -> dict:
        """Stage, but never create or enable, a current saved specialist procedure."""
        source = self.store.workforce_skill_candidate(workforce_id, agent_id, revision)
        slug = re.sub(r"[^a-z0-9]+", "-", str(source["role"]).lower()).strip("-")[:30].strip("-") or "agent"
        instructions = (
            "# Candidate procedure\n\n"
            "Review and adapt this owner-authored instruction for the new task. Prior task completion is not independent quality evidence or permission for new actions.\n\n"
            "## Saved specialist instruction\n\n"
            f"{source['prompt']}\n"
        )
        disclosure = (
            "The three most recent local child tasks contain this exact saved specialist instruction and completed; "
            f"{source['rated_runs']} had owner ratings and {source['positive_ratings']} were positive. "
            "Attribution and ratings are observational, not independent verification. No historical task content, "
            "result, error, feedback, tool scope, credential scope, model or permission scope was copied. "
            "Inspect the saved instruction for sensitive content. Review and edit before requesting a disabled draft; "
            "creation and enablement require separate approvals."
        )
        return {"name": f"{slug}-{agent_id[:8]}-{revision[:8]}",
                "description": f"Candidate from saved Workforce agent {agent_id[:8]} revision {revision[:12]}",
                "instructions": instructions, "source_workforce_revision": revision,
                "workforce_id": workforce_id, "agent_id": agent_id,
                "source_outcome_sha256": source["outcome_sha256"],
                "completed_runs": source["completed_runs"], "rated_runs": source["rated_runs"],
                "positive_ratings": source["positive_ratings"], "disclosure": disclosure}

    def workflow_draft_from_task(self, job_id: str, transforms: list[str] | None = None) -> dict:
        """Prepare an editable draft; do not persist or replay the task."""
        if not isinstance(job_id, str) or not job_id or len(job_id) > 100:
            raise ValueError("task identifier is invalid")
        if transforms is None:
            transforms = []
        if (not isinstance(transforms, list) or len(transforms) > 4
                or any(not isinstance(op, str) or op not in {"trim", "uppercase", "lowercase"} for op in transforms)):
            raise ValueError("workflow text transforms are invalid")
        job = self.store.job(job_id)
        if not job or job["state"] != "completed" or job.get("parent_job_id"):
            raise ValueError("a completed standalone task is required")
        prompt = job.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 10000:
            raise ValueError("task instruction is not suitable for a workflow draft")
        nodes = [{"id": "step-1", "action": "agent", "payload": {"prompt": prompt}, "depends_on": []}]
        for index, operation in enumerate(transforms, start=2):
            previous = f"step-{index - 1}"
            nodes.append({"id": f"step-{index}", "action": "text", "payload": {"operation": operation, "source_step": previous}, "depends_on": [previous]})
        return {"name": "Task workflow draft", "definition": {"nodes": nodes}}

    @staticmethod
    def workflow_draft_from_description(description: str) -> dict:
        """Turn explicit user-authored lines into an editable, inert workflow draft."""
        from .workflow_description import draft_workflow_description
        return draft_workflow_description(description)

    def preview_workflow_text(self, definition: dict) -> dict:
        """Preview pure text steps without persistence, providers or approval callbacks."""
        from .workflow import preview_text_steps
        if not isinstance(definition, dict):
            raise ValueError("workflow definition is invalid")
        nodes = definition.get("nodes")
        if isinstance(nodes, list) and any(isinstance(node, dict) and ("condition" in node or "conditions" in node) for node in nodes):
            raise ValueError("text preview cannot represent conditions")
        return preview_text_steps(self._workflow_steps(definition))

    def preview_workflow(self, definition: dict) -> dict:
        from .workflow import WorkflowRunner

        if not isinstance(definition, dict):
            raise ValueError("workflow definition is invalid")
        steps = self._workflow_steps(definition)
        stages = WorkflowRunner.plan(steps)
        settings = self.settings_provider()
        reports = []
        for step in steps:
            payload = step.payload
            native = step.action == "agent"
            external = step.action == "external_agent"
            # Workflow agent nodes use the runtime's central ToolRegistry; an
            # arbitrary payload allowlist is not an enforceable permission.
            tools = (["read_file", "list_directory", "search_text", "write_file", "inspect_local_html", "inspect_local_html_outline", "inspect_local_html_forms", "fetch_public_html"]
                     if native and settings.tool_policy in {"ask", "allow"} else [])
            role = payload.get("role")
            model = payload.get("model")
            external_record = None
            if external:
                try:
                    from .external_chat_agent import connection_for_binding
                    external_record = connection_for_binding(self.store, payload.get("connection_id", ""))
                except (RuntimeError, ValueError, KeyError, TypeError):
                    external_record = None
            reports.append({
                "id": step.id,
                "action": step.action,
                "assigned_agent": role[:100] if isinstance(role, str) else ("Native agent" if native else None),
                "model": settings.model if native else model[:200] if external and isinstance(model, str) else None,
                "ignored_model_override": isinstance(model, str) and model != settings.model if native else False,
                "tools": tools,
                "required_approval": step.action in {"approval", "external_agent"} or (native and bool(tools)),
                "approval_condition": ("Explicit step approval" if step.action == "approval" else "Separate per-task transfer approval" if external else "Guardian prompts under current policy; file writes and public fetches require approval" if native else "No approval checkpoint declared"),
                "possible_file_effects": ["workspace files through approved write_file tool"] if native and "write_file" in tools else [],
                "blocked_tools": ["run_command on Windows until enforceable sandboxing is verified"] if native else [],
                "external_connection_available": bool(external_record and external_record.get("execution_policy") == "external-delegation" and "delegate" in external_record.get("permissions", [])) if external else None,
                "configured_billing": (external_record.get("billing") if external_record and external_record.get("billing") in {"unknown", "free", "subscription", "api"} else "unknown") if external else None,
                "external_transfer": "Assignment and explicitly selected shared context may be sent after separate approval; remote retention, cost and cancellation cannot be guaranteed." if external else None,
                "risk": "Untrusted remote execution; OMNI-X cannot enforce the remote runtime's internal policy." if external else ("Provider inference and configured local tools may run when executed." if native else "No external execution."),
            })
        return {
            "simulation": True,
            "execution_started": False,
            "approvals_requested": False,
            "provider_calls_sent": False,
            "stages": stages,
            "steps": reports,
            "unavailable_actions": sorted({step.action for step in steps if step.action == "integration"}),
            "usage": {"tokens": "not estimated; no provider request was sent", "cost": "not estimated; no provider request was sent"},
            "policy": {"provider": settings.provider, "model": settings.model, "mode": settings.mode, "tool_policy": settings.tool_policy, "paid_inference_allowed": bool(settings.allow_paid)},
            "limitations": ["A simulation validates the declared plan only. It does not predict model output, provider tokenisation, live costs, provider availability or external-runtime behaviour."],
        }

    def preview_workforce(self, name: str, tasks: list[dict], shared_context: str = "") -> dict:
        """Simulate the current Workforce editor without persisting or executing it."""
        self._validate_workforce(name, tasks, shared_context)
        settings = self.settings_provider()
        agents = []
        for index, task in enumerate(tasks, start=1):
            external = bool(task.get("connection_id"))
            tools = [] if external else list(task.get("allowed_tools", []))
            external_record = self._external_specialist_connection(task["connection_id"]) if external else None
            agents.append({
                "index": index,
                "role": task["role"].strip(),
                "model": task.get("model") or ("connection-selected" if external else settings.model),
                "connection_id": task.get("connection_id") if external else None,
                "external_connection_available": bool(external_record) if external else None,
                "configured_billing": (external_record.get("billing") if external_record.get("billing") in {"unknown", "free", "subscription", "api"} else "unknown") if external else None,
                "tools": tools,
                "required_approval": external or "write_file" in tools or settings.tool_policy == "ask" and bool(tools),
                "approval_condition": "Separate per-task transfer approval" if external else "Guardian prompts under current policy; file writes require approval" if "write_file" in tools else "Guardian policy applies at execution time",
                "possible_file_effects": [tool for tool in tools if tool == "write_file"],
                "external_transfer": "Assignment and shared context may be sent after individual approval; external runtime policy, cost and cancellation cannot be guaranteed." if external else None,
                "risk": "Untrusted remote execution; OMNI-X cannot enforce the remote runtime's internal policy." if external else "Native agent uses current provider and Guardian/tool policy.",
            })
        return {
            "simulation": True,
            "execution_started": False,
            "approvals_requested": False,
            "provider_calls_sent": False,
            "workforce": name.strip(),
            "agents": agents,
            "shared_context_transfer": "Shared context is available to each configured agent; external recipients receive it only after per-agent approval." if any(item.get("connection_id") for item in tasks) else "Shared context is limited to the native Workforce run.",
            "usage": {"tokens": "not estimated; no provider request was sent", "cost": "not estimated; no provider request was sent"},
            "policy": {"provider": settings.provider, "model": settings.model, "mode": settings.mode, "tool_policy": settings.tool_policy, "paid_inference_allowed": bool(settings.allow_paid)},
            "limitations": ["A simulation validates the current editor configuration only. It does not predict provider output, token usage, live costs or external-runtime behaviour."],
        }

    def run_workflow(self, workflow_id: str, cancel: threading.Event | None = None, run_id: str | None = None,
                     execution_policy: dict | None = None) -> dict:
        from .workflow import WorkflowError, WorkflowRunner
        from .workflow_proactive import WorkflowRunAlreadyBound

        run_id = run_id or self.store.start_workflow_run(workflow_id)
        claimed = False
        cancel = cancel or threading.Event()
        stop = _WorkflowStop(cancel)
        policy_row = None
        def agent(payload: dict, event: threading.Event) -> str:
            runtime_store = Store(self.store.path)
            try:
                effective = self._job_settings(policy_row)
                runtime = AgentRuntime(effective, runtime_store, self.workspace, lambda action, deadline=None: self._approve(action, event, deadline), cancel_event=event)
                install_runtime_guards(runtime, effective, lambda: self._job_settings(policy_row))
                result, _ = runtime.run(str(payload.get("prompt", "")), None)
                return result
            finally:
                runtime_store.db.close()
        def external_agent(payload: dict, event: threading.Event) -> dict:
            # Never forward previous step outputs implicitly; only the exact
            # user-authored prompt is sent after a separate delegation approval.
            from .config import load_settings
            from .external_chat_agent import delegate_chat
            allowed = {"connection_id", "model", "prompt", "results"}
            if set(payload) - allowed or not all(isinstance(payload.get(key), str) and payload[key].strip() for key in ("connection_id", "model", "prompt")):
                raise ValueError("external agent step requires connection_id, model and prompt")
            if event.is_set():
                raise WorkflowError("workflow cancelled")
            self._job_settings(policy_row)
            return delegate_chat(self.store, payload["connection_id"], payload["model"], payload["prompt"], load_settings,
                                 lambda action: self._approve(action, event))
        runner = WorkflowRunner(agent=agent, integration=None, external_agent=external_agent,
                                approve=lambda payload: self._approve(str(payload.get("action", "workflow approval")), stop),
                                audit=lambda event, detail: self.store.event("workflow:" + run_id, event, detail))
        try:
            definition = self._saved_workflow(workflow_id)
            policy = self._workflow_execution_policy(workflow_id, definition, execution_policy)
            self.store.bind_workflow_run_revision(run_id, workflow_id, policy["workflow_revision"])
            claimed = True
            policy_row = {"policy_json": json.dumps(policy)}
            steps = self._workflow_steps(definition["definition"])
            result = runner.run(steps, cancel=stop)
            if not self.store.finish_workflow_run(run_id, "completed", result):
                raise WorkflowError("workflow already reached a terminal state")
            return {"run_id": run_id, "state": "completed", "result": result}
        except WorkflowRunAlreadyBound:
            raise
        except Exception as exc:
            state = "cancelled" if cancel.is_set() else "failed"
            self.store.finish_workflow_run(run_id, state, error=str(exc), only_unbound=not claimed)
            raise
        finally:
            runner.close()

    def run_worker_forever(self, idle_seconds: float = 3.0) -> None:
        """Run the managed worker host until idle and no future schedule exists.

        This is the detached Windows entry point.  State is always in SQLite;
        a new process can reclaim rows after a crash without inheriting a live
        Hermes process or session.
        """
        self.start(); idle_since = time.monotonic()
        try:
            while not self._stop.is_set():
                self._wake.clear()
                with self.store._lock:
                    schedules = self.store.db.execute("SELECT MIN(next_run_at) FROM schedules WHERE enabled=1").fetchone()[0]
                    queued_jobs = self.store.db.execute("SELECT 1 FROM jobs WHERE state IN ('queued','running') LIMIT 1").fetchone()
                    workflows = self.store.db.execute("SELECT 1 FROM workflow_runs WHERE state='running' LIMIT 1").fetchone()
                active = queued_jobs is not None or workflows is not None
                if active or schedules:
                    idle_since = time.monotonic()
                elif time.monotonic() - idle_since >= idle_seconds:
                    break
                if schedules is not None:
                    timeout = _idle_wait_timeout(float(schedules), time.time())
                elif active:
                    timeout = 30.0
                else:
                    timeout = min(0.25, max(0.05, idle_seconds - (time.monotonic() - idle_since)))
                self._wake.wait(timeout)
        finally:
            self.close()

    def _loop(self) -> None:
        while not self._stop.is_set() and not self._worker_lock.acquire():
            self._stop.wait(0.25)
        if self._stop.is_set():
            return
        # Only the exclusive queue owner may recover a previous owner's jobs.
        if not self._recovered:
            self.store.recover_orphaned_jobs()
            self._recovered = True
            self._recover_goal_execution()
        while not self._stop.is_set():
            # Clear before inspecting SQLite: changes arriving after this point
            # set the event and cannot be lost between the scan and wait.
            self._wake.clear()
            now = time.time()
            for row in self.store.due_schedules(now):
                if self._stop.is_set():
                    break
                try:
                    kind, parsed_next, recurrence = _parse_schedule(row["schedule"])
                    # Re-parse cron expressions after each fire; intervals use
                    # a fixed duration and one-shot schedules do not recur.
                    next_run = (now + recurrence) if recurrence else (parsed_next if kind == "cron" else None)
                    if row.get("workflow_id"):
                        policy = self._scheduled_workflow_policy(row["id"], row["workflow_id"])
                        # The schedule advance and workflow-run receipt are
                        # committed together. Startup marks interrupted runs
                        # failed for review instead of replaying uncertain
                        # side effects.
                        run_id = self.store.claim_workflow_schedule(row["id"], row["workflow_id"], now, next_run)
                        if run_id:
                            try:
                                self.start_workflow(row["workflow_id"], run_id=run_id, execution_policy=policy)
                            except Exception as exc:
                                self.store.finish_workflow_run(run_id, "failed", error=str(exc))
                                raise
                    else:
                        policy = self._scheduled_task_policy(row["id"])
                        # Schedule advancement and insertion of the durable
                        # queued task are a single SQLite transaction. A
                        # restart therefore recovers this queued occurrence
                        # instead of silently losing it between two writes.
                        if self.store.claim_task_schedule(row["id"], now, next_run, row["prompt"], policy):
                            self._wake.set()
                except Exception as exc:
                    self.store.event("schedule:" + row["id"], "schedule_error", str(exc))
                    # A changed or unbound authority must never fire again
                    # until the owner reviews and recreates the schedule.
                    self.store.set_schedule_enabled(row["id"], False)
            # Keep priority decisions in SQLite until a worker slot is free.
            # Submitting the entire durable queue to ThreadPoolExecutor would
            # hide later high-priority goals behind its unbounded FIFO backlog.
            capacity = self._dispatch_resources.capacity(self._max_workers)
            with self._inflight_lock:
                submitted = set(self._inflight)
                available = min(1000, capacity - len(submitted))
            # Recheck pressure promptly only when it is holding queued work.
            pressure_wait = (available <= 0 and capacity < self._max_workers
                             and len(submitted) < self._max_workers
                             and bool(self.store.queued_job_ids(1, submitted)))
            candidates = self.store.queued_job_ids(available, submitted) if available > 0 else []
            for job_id in candidates:
                if self._stop.is_set():
                    break
                with self._inflight_lock:
                    if len(self._inflight) >= capacity:
                        break
                    if job_id in self._inflight:
                        continue
                    self._inflight.add(job_id)
                try:
                    self._pool.submit(self._run, job_id)
                except RuntimeError:
                    with self._inflight_lock:
                        self._inflight.discard(job_id)
                    if self._stop.is_set():
                        return
                    raise
            with self.store._lock:
                next_schedule = self.store.db.execute("SELECT MIN(next_run_at) FROM schedules WHERE enabled=1").fetchone()[0]
            # The nearest due time drives idle sleep. A 30-second ceiling
            # bounds response to wall-clock changes without constant SQLite
            # polling; enqueue, schedule changes and completion signal wake.
            timeout = _idle_wait_timeout(next_schedule, time.time())
            if pressure_wait:
                timeout = min(timeout, SAMPLE_SECONDS)
            self._wake.wait(timeout)

    def _run(self, job_id: str) -> None:
        # Multiple pollers may see a row; the atomic claim ensures one owner.
        db = Store(self.store.path)
        monitor_stop = threading.Event()
        monitor: threading.Thread | None = None
        claimed = False
        row = {}
        try:
            if not db.claim_job(job_id):
                return
            claimed = True
            row = db.job(job_id) or {}; cancel = self._cancel.setdefault(job_id, threading.Event())
            def observe_cancellation() -> None:
                while not monitor_stop.wait(0.25):
                    try:
                        current = db.job(job_id)
                    except sqlite3.Error:
                        continue
                    if current and current["state"] == "cancelled":
                        cancel.set()
                        return
            monitor = threading.Thread(target=observe_cancellation, name="omnix-job-cancel", daemon=True)
            monitor.start()
            if self._stop.is_set():
                cancel.set()
            try:
                if cancel.is_set(): raise RuntimeError("Task cancelled")
                # A stop can commit after the atomic claim but before this
                # worker reaches execution. Re-read durable ownership at the
                # dispatch boundary so that race never starts a new request.
                current = db.job(job_id)
                if not current or current["state"] != "running":
                    cancel.set()
                    raise RuntimeError("Task cancelled")
                if row.get("deadline") and time.time() > row["deadline"]: raise TimeoutError("task deadline exceeded")
                session_id = row.get("session_id")
                if self._executor:
                    result = self._executor(row["prompt"], session_id)
                else:
                    result, session_id = self._run_omnix_job(row, cancel, job_id)
                completed = db.finish_running_job(job_id, "completed", result=result)
                if completed and row.get("parent_job_id"):
                    try:
                        policy = json.loads(row.get("policy_json") or "{}")
                        if all(isinstance(policy.get(key), str) and policy[key] for key in ("agent_id", "workforce_id", "workforce_revision")):
                            db.generate_workforce_improvement_proposals()
                    except Exception:
                        try:
                            db.event(job_id, "workforce_learning_analysis_failed", "Bounded outcome analysis failed; no proposal was applied.")
                        except Exception:
                            pass  # Analysis must never change task outcome or block execution.
                if completed:
                    goal = db.advance_goal_after_completed_job(job_id)
                    try:
                        self._queue_goal_cursor_if_ready(goal)
                    except Exception:
                        self._pause_blocked_goal_cursor(goal)
            except Exception as exc:
                state = "cancelled" if cancel.is_set() or str(exc) == "Task cancelled" else "failed"
                settled = db.finish_running_job(job_id, state, error=str(exc))
                if settled and not row.get("parent_job_id"):
                    for child_id in db.pause_terminal_goal_after_job(job_id):
                        child_cancel = self._cancel.get(child_id)
                        if child_cancel:
                            child_cancel.set()
                if state == "failed" and row.get("parent_job_id"):
                    try:
                        policy = json.loads(row.get("policy_json") or "{}")
                        if all(isinstance(policy.get(key), str) and policy[key] for key in ("agent_id", "workforce_id", "workforce_revision")):
                            db.generate_workforce_improvement_proposals()
                    except Exception:
                        try:
                            db.event(job_id, "workforce_learning_analysis_failed", "Bounded outcome analysis failed; no proposal was applied.")
                        except Exception:
                            pass
        finally:
            monitor_stop.set()
            if monitor:
                monitor.join()
            if claimed:
                self._cancel.pop(job_id, None)
            if not claimed or row.get("parent_job_id"):
                # A claim may itself cancel a queued child whose parent has
                # already settled. That terminal transition also wakes Goal.
                self._reconcile_goal_descendant(job_id)
            db.db.close()
            with self._inflight_lock: self._inflight.discard(job_id)
            self._wake.set()

    def _scheduled_task_policy(self, schedule_id: str) -> dict:
        policy = self.store.scheduled_task_policy(schedule_id)
        if policy is None:
            raise RuntimeError("Schedule settings binding unavailable; create a new schedule")
        # Capture the intersection at firing as well as checking it again at
        # dispatch. Later permission expansion cannot broaden this occurrence.
        effective = self._job_settings({"policy_json": json.dumps(policy)})
        return _task_policy(effective)

    def _job_settings(self, row: dict) -> Settings:
        policy = json.loads(row.get("policy_json") or "{}")
        current = self.settings_provider()
        latest = _settings_binding(current)
        binding = policy.get("settings_binding") if isinstance(policy, dict) else None
        if (not isinstance(binding, dict) or set(binding) != {"version", "provider", "model", "endpoint_sha256", "free_models"}
                or type(binding.get("version")) is not int or binding["version"] != 1
                or not isinstance(binding.get("free_models"), list) or len(binding["free_models"]) > 2000
                or not all(isinstance(model, str) and 0 < len(model) <= 200 and not re.search(r"[\x00-\x1f\x7f]", model)
                           for model in binding["free_models"])
                or len(set(binding["free_models"])) != len(binding["free_models"])):
            raise RuntimeError("Task settings binding unavailable; queue the task again")
        if any(binding.get(key) != latest[key] for key in ("provider", "model", "endpoint_sha256")):
            raise RuntimeError("Provider configuration changed; queue the task again")
        modes = {"FREE": 0, "SMART": 1, "PERFORMANCE": 2}
        tools = {"deny": 0, "ask": 1, "allow": 2}
        queued_mode, queued_tool = policy.get("mode"), policy.get("tool_policy")
        cost = policy.get("max_cost_usd")
        if (not isinstance(queued_mode, str) or queued_mode not in modes
                or not isinstance(queued_tool, str) or queued_tool not in tools
                or type(policy.get("allow_paid")) is not bool or type(cost) not in (int, float)
                or not math.isfinite(cost) or cost < 0):
            raise RuntimeError("Task settings policy unavailable; queue the task again")
        safe_mode = min((queued_mode, current.mode), key=modes.get)
        tool_policy = min((queued_tool, current.tool_policy), key=tools.get)
        values = {"mode": safe_mode,
                  "allow_paid": safe_mode != "FREE" and policy.get("allow_paid", False) is True and current.allow_paid is True,
                  "max_cost_usd": min(cost, current.max_cost_usd),
                  "tool_policy": tool_policy,
                  "free_models": [model for model in binding["free_models"] if model in current.free_models]}
        if policy.get("specialist_model") and not policy.get("specialist_connection_id"):
            if current.provider != "omniroute" or policy["specialist_model"] not in values["free_models"]:
                raise RuntimeError("Selected specialist model is no longer authorised")
            values["model"] = policy["specialist_model"]
        return replace(current, **values)

    def _run_omnix_job(self, row: dict, cancel: threading.Event, job_id: str) -> tuple[str, str | None]:
        policy = json.loads(row.get("policy_json") or "{}")
        effective = self._job_settings(row)
        trial = "workforce_trial" in policy
        corroboration = "workforce_corroboration" in policy
        evaluation = trial or corroboration
        goal_retry = "goal_check_retry" in policy
        if goal_retry:
            from .goal_check_retry import validate_retry_job
            validate_retry_job(self, row, effective)
            effective = replace(effective, max_steps=1, retry_limit=0,
                                output_token_budget=min(effective.output_token_budget, 512))
        if trial:
            from .workforce_trial import validate_trial_job
            validate_trial_job(self, row, effective)
        if corroboration:
            from .workforce_corroboration import validate_corroboration_job
            validate_corroboration_job(self, row, effective)
        if evaluation:
            effective = replace(effective, max_steps=1, retry_limit=0,
                                output_token_budget=min(effective.output_token_budget, 512))
        knowledge_text = None
        if "reviewed_workforce_knowledge" in policy:
            from .workforce_knowledge import knowledge_route, read_knowledge
            if (policy.get("external_allowed") or policy.get("specialist_connection_id") or policy.get("specialist_model")
                    or any(item.get("connection_id") or item.get("model") for item in policy.get("swarm_tasks", []))):
                raise RuntimeError("Reviewed Brain notes cannot be shared with external specialist connections")
            if policy["reviewed_workforce_knowledge"].get("route") != knowledge_route(effective):
                raise RuntimeError("The configured provider changed; review the Brain notes again")
            reviewed = read_knowledge(policy["reviewed_workforce_knowledge"])
            if row.get("parent_job_id"):
                knowledge_text = reviewed
        if not row.get("parent_job_id") and policy.get("swarm_tasks"):
            if not policy.get("request_budget_id"):
                raise RuntimeError("swarm request budget unavailable")
            result = self.delegate_parallel(job_id, cancel, policy["swarm_tasks"])
            if result["state"] == "cancelled":
                raise RuntimeError("Task cancelled")
            if result["state"] != "completed":
                raise RuntimeError("one or more specialist tasks failed")
            return json.dumps(result, sort_keys=True), None
        if policy.get("specialist_connection_id"):
            from .config import load_settings
            from .external_chat_agent import delegate_chat
            if not row.get("parent_job_id") or policy.get("external_allowed") is not True or policy.get("specialist_tools") != []:
                raise RuntimeError("external specialist policy is invalid")
            budget_id = policy.get("request_budget_id")
            # The remote runtime does not promise token or spending limits.
            # Reserve a conservative admission unit; this is not a billing cap.
            estimated = len(row["prompt"].encode("utf-8")) + 256
            if not isinstance(budget_id, str) or not self.store.reserve_inference_budget(budget_id, estimated):
                raise RuntimeError("shared request or estimated token allowance exhausted")
            # External runtimes do not provide trustworthy aggregate usage;
            # record it as unavailable before dispatch, never as zero usage.
            self.store.record_token_usage(budget_id, {})
            if cancel.is_set():
                raise RuntimeError("Task cancelled")
            result = delegate_chat(self.store, policy["specialist_connection_id"], policy["specialist_model"], row["prompt"], load_settings,
                                   lambda action: self._approve(action, cancel))
            if cancel.is_set():
                raise RuntimeError("Task cancelled; dispatched external work may continue")
            return json.dumps(result, sort_keys=True), None
        runtime_store = Store(self.store.path)
        try:
            runtime = AgentRuntime(effective, runtime_store, self.workspace, lambda action, deadline=None: self._approve(action, cancel, deadline),
                                   cancel_event=cancel,
                                   request_budget_id=json.loads(row.get("policy_json") or "{}").get("request_budget_id"),
                                   strict_model=evaluation or goal_retry or bool(policy.get("specialist_model")),
                                   delegate_handler=None if evaluation or goal_retry else lambda **args: self._delegate_for_job(job_id, cancel, **args),
                                   allowed_tools=[] if goal_retry else policy.get("specialist_tools"),
                                   **({"evaluation_mode": True} if evaluation or goal_retry else {}))
            def current_settings():
                if policy.get("goal_id") or policy.get("goal_step_id") or policy.get("request_budget_id"):
                    from .goal_live_dispatch import require_live_goal_job
                    require_live_goal_job(self.store, job_id)
                current = self._job_settings(row)
                if trial:
                    validate_trial_job(self, row, current)
                if corroboration:
                    validate_corroboration_job(self, row, current)
                if goal_retry:
                    validate_retry_job(self, row, current)
                if "reviewed_workforce_knowledge" in policy:
                    from .workforce_knowledge import read_knowledge
                    read_knowledge(policy["reviewed_workforce_knowledge"])
                return current
            install_runtime_guards(runtime, effective, current_settings)
            if knowledge_text is None:
                result, session_id = runtime.run(row["prompt"], row.get("session_id"))
            else:
                result, session_id = runtime.run(row["prompt"], row.get("session_id"), reference_context=knowledge_text)
            if row.get("parent_job_id") and policy.get("specialist_tools") != []:
                with runtime_store._lock:
                    tool_events = runtime_store.db.execute("SELECT 1 FROM events WHERE task_id=? AND kind='tool_result' LIMIT 1", (runtime.last_task_id,)).fetchone()
                if not tool_events:
                    raise RuntimeError("delegated child completed without a verified tool result")
            return result, session_id
        finally:
            if evaluation and "runtime" in locals() and getattr(runtime, "last_task_id", None):
                self.store.event(job_id, "workforce_trial_runtime_task", runtime.last_task_id)
            runtime_store.db.close()

    def _delegate_for_job(self, parent_job_id: str, cancel: threading.Event, prompt: str, role: str = "specialist", specialist_policy: dict | None = None) -> str:
        if cancel.is_set() or self._stop.is_set():
            raise RuntimeError("Task cancelled")
        # Bound nesting and execute children independently of waiting pool
        # workers, so a saturated pool cannot deadlock its own delegation.
        seen: set[str] = set()
        ancestor = parent_job_id
        while ancestor:
            if ancestor in seen or len(seen) >= 4:
                raise RuntimeError("Delegation depth limit reached")
            seen.add(ancestor)
            parent = self.store.job(ancestor)
            if not parent:
                raise RuntimeError("Delegation parent not found")
            ancestor = parent.get("parent_job_id")
        child_budget = max(30.0, float(getattr(self.settings, "child_task_timeout_seconds", self.settings.request_timeout_seconds * 2)))
        if not self._delegation_slots.acquire(blocking=False):
            raise RuntimeError("Delegation capacity reached")
        try:
            child = self.enqueue(prompt, parent_job_id=parent_job_id, deadline_seconds=child_budget, delegation_role=role, require_running_parent=True, specialist_policy=specialist_policy)
        except Exception:
            self._delegation_slots.release()
            raise
        deadline = time.monotonic() + max(30.0, float(getattr(self.settings, "parent_orchestration_timeout_seconds", self.settings.request_timeout_seconds * 3)))
        # A concurrent queue poller may also see the child; claim_job permits
        # only one of the two to execute it. Track the helper through shutdown
        # so queue ownership is not released while it is still running.
        def run_child() -> None:
            try:
                self._run(child)
            finally:
                with self._child_threads_lock:
                    self._child_threads.discard(threading.current_thread())
                self._delegation_slots.release()
        thread = threading.Thread(target=run_child, name="omnix-delegated-child", daemon=True)
        try:
            with self._child_threads_lock:
                self._child_threads.add(thread)
                thread.start()
        except RuntimeError:
            with self._child_threads_lock:
                self._child_threads.discard(thread)
            self._delegation_slots.release()
            self.cancel(child)
            raise
        # Parent waiting and child execution have independent bounded budgets.
        while time.monotonic() < deadline:
            if cancel.is_set():
                self.cancel(child); raise RuntimeError("Task cancelled")
            with self.store._lock:
                row = self.store.job(child)
            if row and row["state"] in {"completed", "failed", "cancelled"}:
                if row["state"] != "completed":
                    raise RuntimeError(f"delegated child {child} {row['state']}: {row.get('error')}")
                return json.dumps({"child_job_id": child, "role": role, "result": row.get("result")}, sort_keys=True)
            time.sleep(.1)
        self.cancel(child)
        raise TimeoutError(f"delegated child {child} timed out")

    def delegate_parallel(self, parent_job_id: str, cancel: threading.Event, tasks: list[dict[str, str]]) -> dict:
        """Run at most three existing, policy-inheriting delegations concurrently.

        Results are returned in request order; no child output is represented as
        verified synthesis. The existing shared delegation semaphore, parent
        state checks, cancellation and depth limits remain authoritative.
        """
        if not isinstance(tasks, list) or not 1 <= len(tasks) <= 3:
            raise ValueError("one to three specialist tasks are required")
        for item in tasks:
            if not isinstance(item, dict) or set(item) - {"prompt", "role", "model", "allowed_tools", "connection_id", "agent_id", "workforce_id", "workforce_name", "workforce_revision"}:
                raise ValueError("invalid specialist task")
            if not isinstance(item.get("prompt"), str) or not item["prompt"].strip() or len(item["prompt"]) > 10000:
                raise ValueError("specialist prompt must contain 1 to 10000 characters")
            if not isinstance(item.get("role", "specialist"), str) or not 1 <= len(item.get("role", "specialist")) <= 100:
                raise ValueError("specialist role must contain 1 to 100 characters")
        if cancel.is_set() or self._stop.is_set():
            raise RuntimeError("Task cancelled")
        def execute(item: dict[str, str]) -> dict:
            try:
                policy = {"specialist_tools": item.get("allowed_tools", []), "specialist_model": item.get("model"), "specialist_connection_id": item.get("connection_id"),
                          "agent_id": item.get("agent_id"), "workforce_id": item.get("workforce_id"),
                          "workforce_name": item.get("workforce_name"), "workforce_revision": item.get("workforce_revision")}
                return {"state": "completed", **json.loads(self._delegate_for_job(parent_job_id, cancel, item["prompt"], item.get("role", "specialist"), specialist_policy=policy))}
            except Exception:
                # Details remain in the durable child job; do not expose arbitrary
                # exception text from a provider in the aggregate response.
                return {"state": "cancelled" if cancel.is_set() else "failed", "role": item.get("role", "specialist")}
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=len(tasks), thread_name_prefix="omnix-swarm") as pool:
            results = list(pool.map(execute, tasks))
        state = "cancelled" if cancel.is_set() else "completed" if all(item["state"] == "completed" for item in results) else "failed"
        # Deterministic compilation, not an AI-authored claim of verification.
        synthesis = "\n\n".join(f"{item.get('role', 'specialist')} ({item['state']}):\n{item.get('result') or 'No result available.'}" for item in results)
        return {"state": state, "children": results, "synthesis": synthesis}

