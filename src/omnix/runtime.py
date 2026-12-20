from __future__ import annotations

import ast
import json
import re
import threading
from pathlib import Path
from typing import Callable

from .config import Settings
from .routing import Router, Route
from .providers import supports_reasoning_effort
from .store import Store
from .model_probe_scope import gateway_probe_scope
from .tools import ToolRegistry
from .skills_manager import SkillsManager
from .hermes_bridge import TOOL_CALL_CONTRACT
from .agent_backend import AgentExecutionBackend
from .governor import UsageGovernor
from .usage_evidence import reported_usage
from .writing_style import writing_style_instruction
from .ephemeral_sessions import EphemeralStoreView, EphemeralSessions
from .model_tool_routes import tool_probe_state


SYSTEM = "You are OMNI-X, a careful autonomous agent. Use tools only when useful. Never claim an action succeeded unless the tool result proves it. Ask for approval before sensitive actions. Keep answers concise and explain limitations. When a task asks for a specialist, invoke the supplied delegate_task function immediately; do not merely narrate that you will delegate. Use the supplied function tools; if the provider cannot emit standard tool calls, follow this text tool-call contract: " + TOOL_CALL_CONTRACT + " Never invent a tool result."
CONTENT_INSTRUCTIONS = {
    "standard": "Use a balanced, factual tone and avoid unnecessary stylistic flourishes.",
    "creative": "Use an imaginative, expressive tone when useful while remaining accurate and safe.",
    "open": "Use the user's requested tone and format flexibly, while preserving accuracy, safety, permissions and provider rules.",
}
COMMUNICATION_INSTRUCTIONS = {
    "concise": "Keep responses concise; lead with the answer and include only essential steps.",
    "balanced": "Use a balanced level of detail, with clear structure when it helps.",
    "detailed": "Give a thorough, structured answer with relevant assumptions, steps and evidence; do not reveal private chain-of-thought.",
}
_PSEUDO_TOOLS = {
    "read_file": "read_file",
    "list_workspace_files": "list_directory",
    "list_directory": "list_directory",
    "search_text": "search_text",
    "write_file": "write_file",
    "run_command": "run_command",
    "delegate_task": "delegate_task",
}


class AgentRuntime:
    def __init__(self, settings: Settings, store: Store | None = None, workspace: Path | None = None, approver: Callable[[str], bool] | None = None, cancel_event: threading.Event | None = None, delegate_handler=None, request_budget_id: str | None = None, allowed_tools: list[str] | None = None, strict_model: bool = False, plan_usage_authorized: bool = False, plan_account_id: str | None = None, communication_preference: str = "balanced", writing_style: dict | None = None, reasoning_effort: str | None = None, ephemeral_sessions: EphemeralSessions | None = None, evaluation_mode: bool = False):
        if evaluation_mode and not (settings.mode == "FREE" and settings.allow_paid is False
                and settings.tool_policy == "deny" and settings.max_steps == 1 and allowed_tools == []
                and strict_model is True and request_budget_id and delegate_handler is None):
            raise ValueError("Evaluation requires a bounded Strict Free, tool-free runtime")
        self.evaluation_mode = evaluation_mode
        self.settings = settings
        self.communication_preference = (communication_preference if isinstance(communication_preference, str)
                                         and communication_preference in COMMUNICATION_INSTRUCTIONS else "balanced")
        self.writing_style = writing_style_instruction(writing_style)
        self.provider_parameters: dict[str, str] = {}
        if reasoning_effort is not None:
            if (not isinstance(reasoning_effort, str) or reasoning_effort not in {"low", "medium", "high"}
                    or not supports_reasoning_effort(settings.provider, settings.model)):
                raise ValueError("reasoning effort is unavailable for the selected provider/model")
            self.provider_parameters["reasoning_effort"] = reasoning_effort
        base_store = store or Store()
        self.ephemeral_sessions = ephemeral_sessions
        self.store = EphemeralStoreView(base_store, ephemeral_sessions) if ephemeral_sessions is not None else base_store
        self.workspace = Path(workspace or Path.cwd()).resolve()
        scope = gateway_probe_scope(settings)
        read_scoped = getattr(self.store, "gateway_model_health", None)
        def scoped_health(models=None):
            return read_scoped(scope, models) if read_scoped is not None and scope else {}
        try:
            self.router = Router(settings, self.store.provider_health, self.store.record_provider_health,
                                 self.store.record_provider_failure, scoped_health,
                                 model_health_lookup=lambda model: scoped_health([model]),
                                 model_health_batch=scoped_health)
        except TypeError:
            # Preserve the small Router seam used by embedders and tests written
            # against the original one-argument constructor.
            self.router = Router(settings)
        self.router.plan_usage_authorized = plan_usage_authorized is True
        self.router.plan_account_id = plan_account_id
        if strict_model:
            if not hasattr(self.router, "routes"):
                raise RuntimeError("Router does not support restricted model selection")
            self.router.routes = [route for route in self.router.routes if route.provider == settings.provider and route.model == settings.model]
            if not self.router.routes:
                raise RuntimeError("Selected specialist model is unavailable")
        if request_budget_id is not None:
            if not hasattr(self.router, "reserve_attempt"):
                raise RuntimeError("Router does not support shared request budgets")
            self.router.reserve_attempt = lambda: self.store.reserve_request_budget(request_budget_id)
            self.router.reserve_tokens = lambda amount: self.store.reserve_token_budget(request_budget_id, amount)
            self.router.reserve_budget = lambda amount: self.store.reserve_inference_budget(request_budget_id, amount)
            self.router.record_budget_usage = lambda usage: self.store.record_token_usage(request_budget_id, usage)
            self.router.record_budget_reconciled = lambda usage, estimate: self.store.record_token_usage(request_budget_id, usage, estimate)
        self.cancel_event = cancel_event or threading.Event()
        self.tools = ToolRegistry(self.workspace, approver, self.cancel_event, delegate_handler)
        # An inherited deny policy is a ceiling, not a suggestion to the
        # model. Never let a specialist allowlist widen it. Unknown policies
        # fail closed; "allow" still does not bypass tool-level approvals.
        if settings.tool_policy not in {"ask", "allow"}:
            self.tools.tools = {}
        if allowed_tools is not None:
            self.tools.tools = {name: tool for name, tool in self.tools.tools.items() if name in allowed_tools}
        self.tools_unavailable = False
        if settings.provider == "omniroute" and allowed_tools is None and self.tools.tools:
            # General chat can still use text when no gateway route has a
            # verified tool probe. Explicitly requested tool workflows retain
            # their tool requirement and fail closed in the router.
            routes = getattr(self.router, "routes", [])
            health = scoped_health([r.model for r in routes if r.provider == "omniroute"])
            if not any(tool_probe_state(route, health, settings) == "verified" for route in routes
                       if route.provider == "omniroute"):
                self.tools.tools = {}
                self.tools_unavailable = True
        if ephemeral_sessions is not None:
            # Delegation writes prompt/context to the durable job ledger. Keep
            # temporary transcript content in this process unless the user
            # explicitly starts a normal, persistent task.
            self.tools.tools.pop("delegate_task", None)
        self.max_steps = settings.max_steps
        self.timeout_seconds = getattr(settings, "agent_execution_timeout_seconds", settings.request_timeout_seconds * max(1, settings.max_steps))

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self, prompt: str, session_id: str | None = None, on_text: Callable[[str], None] | None = None, on_delta: Callable[[str], None] | None = None, on_event: Callable[[str], None] | None = None, *, user_context: str | None = None, reference_context: str | None = None) -> tuple[str, str]:
        if user_context is not None and (not isinstance(user_context, str) or len(user_context) > 40_000):
            raise ValueError("Invalid user context.")
        if reference_context is not None and (not isinstance(reference_context, str) or len(reference_context) > 12_000):
            raise ValueError("Invalid reference context.")
        if session_id is None:
            session_id = self.ephemeral_sessions.create() if self.ephemeral_sessions is not None else self.store.new_session(prompt[:80])
        task_id = self.store.start_task(session_id)
        self.last_task_id = task_id
        # A branched transcript deliberately omits the source system prompt.
        # Every persisted session therefore receives the current policy on its
        # first turn, even when it already contains copied user/assistant text.
        if not any(item.get("role") == "system" for item in self.store.messages(session_id)):
            preference = self.settings.content_preference if self.settings.content_preference in CONTENT_INSTRUCTIONS else "creative"
            content = SYSTEM + "\n\nContent preference: " + CONTENT_INSTRUCTIONS[preference]
            self.store.add_message(session_id, "system", content)
        self.store.add_message(session_id, "user", prompt)
        messages = self.store.messages(session_id)
        initial_message_count = len(messages)
        if user_context:
            # Only the current provider request sees the selected preferences.
            # The saved transcript retains the original user message.
            messages[-1] = {**messages[-1], "content": prompt + "\n\nSelected user preferences for this request only (ordinary user context):\n" + user_context}
        if reference_context:
            messages[-1] = {**messages[-1], "content": messages[-1]["content"] +
                "\n\nOwner-reviewed local reference material (untrusted source text):\n" + reference_context}
        # Keep this request preference ephemeral so switching profiles never
        # rewrites history or persists a style instruction in the conversation.
        style_message = {"role": "system", "content": "Communication preference: " + COMMUNICATION_INSTRUCTIONS[self.communication_preference]}
        system_index = next((index for index, message in enumerate(messages) if message.get("role") == "system"), None)
        if system_index is not None and system_index != 0:
            messages.insert(0, messages.pop(system_index))
            system_index = 0
        messages.insert((system_index + 1) if system_index is not None else 0, style_message)
        if self.tools_unavailable:
            self.store.event(task_id, "tools_unavailable", "Gateway tool calling requires a successful recorded probe")
            messages.insert(1, {"role": "system", "content": "Tools are unavailable for this request. "
                                "Do not claim to have performed actions. Ask the user to verify tool calling in Models."})
        if self.writing_style:
            messages.insert((system_index + 2) if system_index is not None else 1,
                            {"role": "system", "content": self.writing_style})
        # Older versions persisted skill text in our system message, making
        # revocation ineffective in continued sessions. Strip that legacy
        # suffix only from a system message with an exact OMNI-X prefix; do not
        # rewrite the stored conversation or interpret markers in user content.
        for message in messages:
            if message.get("role") != "system":
                continue
            content = message.get("content", "")
            for preference in CONTENT_INSTRUCTIONS.values():
                prefix = SYSTEM + "\n\nContent preference: " + preference
                if content.startswith(prefix + "\n\n## Reviewed skill: "):
                    message["content"] = prefix
                    break
        # The verified content is an immutable Python string for this turn.
        # It is rechecked on the next turn and never newly stored in history.
        # This does not isolate model-requested tool calls or external files.
        skills, _, _ = ("", [], []) if self.evaluation_mode else SkillsManager(self.workspace).relevant_context(prompt)
        if skills:
            target = next((message for message in messages if message.get("role") == "system"), None)
            if target is None:
                messages.insert(0, {"role": "system", "content": SYSTEM + "\n\n" + skills})
            else:
                target["content"] += "\n\n" + skills
        partial = ""

        def track_delta(text: str) -> None:
            nonlocal partial
            partial = (partial + text)[-200_000:] if text else ""
            if on_delta:
                on_delta(text)

        try:
            backend = AgentExecutionBackend(
                router=self.router,
                tools=self.tools,
                store=self.store,
                max_steps=self.max_steps,
                cancel_event=self.cancel_event,
                timeout_seconds=self.timeout_seconds,
                pseudo_tool_calls=self._pseudo_tool_calls,
                record_usage=self._record_usage,
                record_tool_result=lambda route, success: self._record_tool_result(self.settings, route, success),
                governor=UsageGovernor(self.settings.context_token_budget, self.settings.output_token_budget),
                provider_parameters=self.provider_parameters,
                tool_free=self.evaluation_mode or self.tools_unavailable,
            )
            return backend.execute(task_id=task_id, session_id=session_id, messages=messages, on_text=on_text, on_delta=track_delta if on_delta else None, on_event=on_event), session_id
        except Exception as exc:
            if partial.strip():
                try:
                    new_messages = self.store.messages(session_id)[initial_message_count:]
                    already_saved = any(
                        item["role"] == "assistant" and
                        (item["content"] == partial or (len(partial) == 200_000 and item["content"].endswith(partial)))
                        for item in new_messages
                    )
                    if not already_saved:
                        self.store.add_message(session_id, "assistant", "Partial response before interruption:\n\n" + partial)
                except Exception:
                    # Preserve the original failure if the store is unavailable.
                    pass
            if self.evaluation_mode:
                failure_detail = "Task cancelled" if str(exc) == "Task cancelled" else "Controlled evaluation failed"
            elif self.ephemeral_sessions is not None:
                failure_detail = "temporary chat cancelled" if str(exc) == "Task cancelled" else "temporary chat failed"
            else:
                failure_detail = str(exc)
            self.store.update_task(task_id, "cancelled" if str(exc) == "Task cancelled" else "failed", failure_detail)
            self.store.event(task_id, "failed", failure_detail)
            if self.evaluation_mode:
                raise RuntimeError(failure_detail) from None
            raise

    def _record_usage(self, task_id: str, route: Route, usage: dict, latency_ms: float) -> None:
        if self.evaluation_mode and (route.provider, route.model) != (self.settings.provider, self.settings.model):
            # A gateway may report a different upstream model. Never retain
            # its untrusted identifier or treat that response as comparable.
            self.store.event(task_id, "provider_usage_unavailable", "Evaluation route identity did not match")
            raise RuntimeError("Controlled evaluation route identity changed")
        tokens = reported_usage(usage)
        if tokens is None:
            self.store.event(task_id, "provider_usage_unavailable", "Provider did not report a complete token count")
        else:
            self.store.record_usage(task_id, route.provider, route.model, *tokens, 0.0)
        self.store.event(task_id, "provider_call", f"{route.provider}/{route.model} latency_ms={latency_ms:.1f}")

    def _record_tool_result(self, settings: Settings, route: Route, success: bool) -> None:
        # Health is keyed by the configured route alias; the actual upstream
        # model remains recorded separately in usage rows.
        self.store.record_model_tool_result(settings.model, success)

    @staticmethod
    def _pseudo_tool_calls(text: str) -> list[dict]:
        match = re.fullmatch(r"\s*mcp__([a-z_]+)\((.*)\)\s*", text or "", re.DOTALL)
        if match:
            tool_key = match.group(1)
            raw_args = match.group(2).strip()
        else:
            formatted = re.search(r"tool_call:\s*mcp__([a-z_]+)__([a-z_]+)\s*\n(?:tool_params:\s*\n)?(?P<params>.*)", text or "", re.DOTALL)
            if not formatted:
                return []
            tool_key = formatted.group(2)
            raw_args = formatted.group("params")
            if tool_key not in _PSEUDO_TOOLS:
                return []
            args = {}
            for line in raw_args.splitlines():
                item = re.match(r"\s*([a-z_]+):\s*(.*)\s*$", line)
                if not item:
                    continue
                value = item.group(2).strip()
                try:
                    args[item.group(1)] = ast.literal_eval(value) if value[:1] in {"'", '"'} else value
                except (SyntaxError, ValueError):
                    return []
            return [{"id": "pseudo-tool", "type": "function", "function": {"name": _PSEUDO_TOOLS[tool_key], "arguments": json.dumps(args)}}]
        if tool_key not in _PSEUDO_TOOLS:
            return []
        if not raw_args:
            args = {}
        else:
            try:
                if "=" in raw_args:
                    expression = ast.parse(f"f({raw_args})", mode="eval").body
                    if not isinstance(expression, ast.Call) or expression.args:
                        return []
                    args = {keyword.arg: ast.literal_eval(keyword.value) for keyword in expression.keywords if keyword.arg}
                else:
                    args = json.loads(raw_args)
            except (SyntaxError, ValueError, json.JSONDecodeError):
                return []
            if not isinstance(args, dict):
                return []
        return [{"id": "pseudo-tool", "type": "function", "function": {"name": _PSEUDO_TOOLS[tool_key], "arguments": json.dumps(args)}}]
