"""Deterministic per-task usage governor for context and output budgets."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .optimize import estimate_tokens, truncate_to_budget


@dataclass(frozen=True)
class GovernorDecision:
    messages: list[dict[str, Any]]
    estimated_prompt_tokens: int
    max_output_tokens: int


class UsageGovernor:
    """Bound model context without granting the model authority over budgets."""

    def __init__(self, context_token_budget: int = 12_000, output_token_budget: int = 2_048):
        if context_token_budget < 256 or output_token_budget < 1:
            raise ValueError("usage budgets are too small")
        self.context_token_budget = context_token_budget
        self.output_token_budget = output_token_budget

    def prepare(self, messages: list[dict[str, Any]]) -> GovernorDecision:
        if not isinstance(messages, list):
            raise ValueError("messages must be a list")
        ordered = [dict(item) for item in messages if isinstance(item, dict)]
        # Repeated tool outputs are common when a bounded workflow retries an
        # identical read. Keep the newest occurrence while preserving the
        # chronological order and every system/user/assistant instruction.
        latest = len(ordered) - 1
        seen_tool_results: set[tuple[str, str]] = set()
        compacted: list[dict[str, Any]] = []
        for index in range(len(ordered) - 1, -1, -1):
            item = ordered[index]
            if item.get("role") == "tool" and index != latest:
                identity = (str(item.get("name") or ""), str(item.get("content") or ""))
                if identity in seen_tool_results:
                    continue
                seen_tool_results.add(identity)
            compacted.append(item)
        ordered = list(reversed(compacted))
        system_messages = [item for item in ordered if item.get("role") == "system"]
        latest = ordered[-1] if ordered and ordered[-1].get("role") != "system" else None
        mandatory = system_messages + ([latest] if latest else [])
        selected: list[dict[str, Any]] = []
        used = 0
        for item in mandatory:
            text = str(item.get("content") or "")
            clipped = truncate_to_budget(text, max(1, self.context_token_budget - used))
            selected.append({**item, "content": clipped})
            used += estimate_tokens(clipped)
        for item in reversed(ordered):
            if item in mandatory or used >= self.context_token_budget:
                continue
            remaining = max(1, self.context_token_budget - used)
            clipped = truncate_to_budget(str(item.get("content") or ""), remaining)
            selected.insert(len(system_messages), {**item, "content": clipped})
            used += estimate_tokens(clipped)
        # The truncation marker itself consumes tokens, so enforce the final
        # bound after assembling all messages rather than trusting estimates.
        while selected and estimate_tokens("\n".join(str(item.get("content") or "") for item in selected)) > self.context_token_budget:
            candidate = next((index for index, item in enumerate(selected) if item.get("role") not in {"system", "user"}), None)
            if candidate is None:
                candidate = 0
            content = str(selected[candidate].get("content") or "")
            selected[candidate] = {**selected[candidate], "content": content[: max(1, len(content) - 16)]}
        used = estimate_tokens("\n".join(str(item.get("content") or "") for item in selected))
        return GovernorDecision(selected, used, self.output_token_budget)
