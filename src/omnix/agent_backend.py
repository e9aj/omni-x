"""Native execution backend for the unified OMNI-X runtime.

This module adapts the actual Hermes Agent execution boundary: a bounded
conversation loop, assistant tool-call dispatch, tool-result continuation, and
terminal finalisation.  The upstream implementation is ``agent.conversation_loop``
and ``agent.tool_executor`` in NousResearch/hermes-agent (MIT); OMNI-X injects
its own Router, SQLite session store, reviewed skills, and permission-gated
ToolRegistry so there is one engine and one security boundary.

This is an execution adapter, not a claim that Hermes' optional browser,
scheduler, and delegated-worker services are embedded.
"""

from __future__ import annotations

import json
import hashlib
import inspect
import time
from typing import Any, Callable

from .hermes_bridge import extract_tool_calls
from .governor import UsageGovernor
from .optimize import compress_terminal_output


def _router_option_names(complete, option_names):
    """Resolve the router's supported options once per execution.

    The legacy three-argument seam remains available when inspection or
    binding fails. Provider exceptions are never interpreted as a reason to
    replay a request.
    """
    try:
        signature = inspect.signature(complete)
        accepts_extra = any(item.kind == inspect.Parameter.VAR_KEYWORD for item in signature.parameters.values())
        names = {name for name in option_names if accepts_extra or name in signature.parameters}
        signature.bind(None, None, None, **dict.fromkeys(names))
        return names
    except (TypeError, ValueError):
        return None


class AgentExecutionBackend:
    """Run a bounded task using OMNI-X routing, tools and persistence."""

    def __init__(
        self,
        *,
        router: Any,
        tools: Any,
        store: Any,
        max_steps: int,
        cancel_event: Any,
        timeout_seconds: float,
        pseudo_tool_calls: Callable[[str], list[dict[str, Any]]],
        record_usage: Callable[[str, Any, dict[str, Any], float], None],
        record_tool_result: Callable[[Any, bool], None] | None = None,
        governor: UsageGovernor | None = None,
        provider_parameters: dict[str, Any] | None = None,
        tool_free: bool = False,
    ) -> None:
        self.router = router
        self.tools = tools
        self.store = store
        self.max_steps = max_steps
        self.cancel_event = cancel_event
        self.timeout_seconds = timeout_seconds
        self.pseudo_tool_calls = pseudo_tool_calls
        self.record_usage = record_usage
        self.record_tool_result = record_tool_result
        self.governor = governor or UsageGovernor()
        self.provider_parameters = dict(provider_parameters or {})
        self.tool_free = tool_free
        effort = self.provider_parameters.get("reasoning_effort")
        if set(self.provider_parameters) - {"reasoning_effort"} or (effort is not None and (not isinstance(effort, str) or effort not in {"low", "medium", "high"})):
            raise ValueError("unsupported provider generation parameter")

    def execute(
        self,
        *,
        task_id: str,
        session_id: str,
        messages: list[dict[str, Any]],
        on_text: Callable[[str], None] | None = None,
        on_delta: Callable[[str], None] | None = None,
        on_event: Callable[[str], None] | None = None,
    ) -> str:
        """Execute until the model returns a final turn or the bounded loop stops.

        Completion is model- and evidence-driven: narrative alone is never
        converted into a tool result, and every tool continuation contains the
        actual result returned by the injected tool registry.
        """
        deadline = time.monotonic() + self.timeout_seconds
        if hasattr(self.tools, "set_deadline"):
            self.tools.set_deadline(deadline)
        saw_tool_result = False
        # Positions are recorded only after a real tool call. User-supplied
        # text that resembles a tool result is never eligible for compaction.
        pseudo_tool_results: dict[int, str] = {}
        unresolved_tool_errors: set[bytes] = set()
        saw_assistant_turn = False
        complete = self.router.complete
        option_names = {"requires_tools", "cancel_event", "deadline", "parameters"}
        if on_delta is not None:
            option_names.add("on_delta")
        router_options = _router_option_names(complete, option_names)

        for step in range(self.max_steps):
            if self.cancel_event.is_set():
                raise RuntimeError("Task cancelled")
            if time.monotonic() > deadline:
                raise RuntimeError("Task timeout exceeded")

            self.store.event(task_id, "step_started", str(step + 1))
            if on_event:
                on_event("Thinking")
            schemas = self.tools.schemas()
            decision = self.governor.prepare(messages, additional_context=schemas,
                                             **({"pseudo_tool_results": pseudo_tool_results} if pseudo_tool_results else {}))
            messages = decision.messages
            prompt_estimate = decision.estimated_prompt_tokens
            original_estimate = decision.original_prompt_tokens
            self.store.event(task_id, "prompt_metrics", json.dumps({
                "message_count": len(messages),
                "estimated_prompt_tokens": prompt_estimate,
                "original_estimated_prompt_tokens": original_estimate,
                "estimated_tokens_saved": decision.estimated_tokens_saved,
                "duplicate_tool_results": decision.duplicate_tool_results,
                "estimated_output_token_ceiling": decision.max_output_tokens,
                "forecast_total_tokens": prompt_estimate + decision.max_output_tokens,
                "context_budget_tokens": self.governor.context_token_budget,
                "context_remaining_tokens": max(0, self.governor.context_token_budget - prompt_estimate),
                "estimate_kind": "JSON character-count heuristic; not provider billing",
            }, sort_keys=True))
            options = {"requires_tools": bool(schemas), "cancel_event": self.cancel_event, "deadline": deadline,
                       "parameters": {"max_tokens": decision.max_output_tokens, **self.provider_parameters}}
            if on_delta is not None:
                on_delta("")  # Start a new provisional provider turn.
                options["on_delta"] = on_delta
            recorder = lambda r, u, latency: self.record_usage(task_id, r, u, latency)
            if router_options is None:
                # Older embedders may provide the original three-argument seam.
                response, route = complete(messages, schemas, recorder)
            else:
                supported = {key: value for key, value in options.items() if key in router_options}
                response, route = complete(messages, schemas, recorder, **supported)
            if self.cancel_event.is_set():
                raise RuntimeError("Task cancelled")
            if time.monotonic() > deadline:
                raise RuntimeError("Task timeout exceeded")
            message = response["choices"][0]["message"]
            saw_assistant_turn = True
            text = message.get("content") or ""
            hermes_calls, cleaned_text = extract_tool_calls(text)
            calls = message.get("tool_calls") or hermes_calls or self.pseudo_tool_calls(text)
            native_tool_calls = bool(message.get("tool_calls"))
            if self.tool_free and calls:
                raise RuntimeError("Tool calls are unavailable for this request")

            if calls and not native_tool_calls:
                text = cleaned_text
            if calls:
                text = ""
            if text:
                self.store.add_message(session_id, "assistant", text)
                if on_text:
                    on_text(text)

            if not calls:
                # This is the general Hermes turn-finalisation rule. A model
                # that narrated an intended action without emitting a call gets
                # one bounded continuation; no task-specific prompt matching is
                # used and no action is claimed without tool evidence.
                if not self.tool_free and (self._needs_continuation(text, saw_tool_result, step) or (unresolved_tool_errors and step < self.max_steps - 1)):
                    messages.append({"role": "assistant", "content": text})
                    messages.append({
                        "role": "user",
                        "content": (
                            "Continue the task using the available tools when work remains. "
                            "Do not claim completion without inspecting the relevant tool output. "
                            "If the task is complete, provide a concise evidence-based summary."
                        ),
                    })
                    self.store.event(task_id, "tool_call_retry", "provider returned narrative without an executable call")
                    continue
                if unresolved_tool_errors:
                    raise RuntimeError("Agent stopped after a tool error without verified recovery")
                self.store.update_task(task_id, "completed")
                self.store.event(task_id, "verified", "final model turn returned after execution loop")
                self.store.event(task_id, "completed", route.provider)
                return text

            messages.append({"role": "assistant", "content": text, "tool_calls": calls})
            for call in calls:
                if self.cancel_event.is_set():
                    raise RuntimeError("Task cancelled")
                if time.monotonic() > deadline:
                    raise RuntimeError("Task timeout exceeded")
                try:
                    raw_args = json.loads(call["function"].get("arguments") or "{}")
                    name = call["function"].get("name")
                    args = self.tools.normalize_arguments(name, raw_args) if hasattr(self.tools, "normalize_arguments") else raw_args
                except (KeyError, TypeError, json.JSONDecodeError) as exc:
                    raise RuntimeError(f"Invalid tool call from model: {exc}") from exc
                except ValueError as exc:
                    raise RuntimeError(f"Invalid tool call from model: {exc}") from exc
                if on_event:
                    on_event("Running tool: " + str(name)[:100])
                raw_result = self.tools.call(name, args)
                saw_tool_result = True
                # Only the same operation succeeding can clear its failure;
                # unrelated successful calls must not imply recovery. Keep a
                # digest rather than another copy of potentially private args.
                fingerprint = hashlib.sha256(json.dumps([name, args], sort_keys=True, ensure_ascii=True).encode("utf-8")).digest()
                if raw_result.startswith("Tool error:"):
                    unresolved_tool_errors.add(fingerprint)
                else:
                    unresolved_tool_errors.discard(fingerprint)
                if self.record_tool_result:
                    self.record_tool_result(route, not raw_result.startswith("Tool error:"))
                result = (raw_result if route.provider == "omniroute" else
                          compress_terminal_output(raw_result, retain_diagnostic_tail=name == "run_command"))
                if native_tool_calls:
                    messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "name": name, "content": result})
                else:
                    pseudo_tool_results[len(messages)] = name
                    messages.append({"role": "user", "content": f"OMNI-X tool result ({name}):\n{result}"})
                self.store.add_message(session_id, "tool", f"{name}: {result}")
                self.store.event(task_id, "tool_result", name)

        raise RuntimeError(f"Agent stopped after {self.max_steps} steps without completing")

    @staticmethod
    def _needs_continuation(text: str, saw_tool_result: bool, step: int) -> bool:
        """Continue only for an actionable-looking narrative, generically."""
        if not text or saw_tool_result:
            return False
        lower = text.lower()
        # A model can narrate an intended action instead of emitting its
        # function call. Give it a bounded opportunity to correct that generic
        # protocol error; this is not task/benchmark word matching.
        return step < 2 and any(marker in lower for marker in (
            "i'll ", "i will ", "next i", "let me ", "use the tool", "tool_call", "tool_params",
            "delegat", "specialist", "create", "write", "inspect", "run",
        ))
