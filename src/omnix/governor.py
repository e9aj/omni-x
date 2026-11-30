"""Deterministic per-task context and output limits."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from .optimize import estimate_tokens


@dataclass(frozen=True)
class GovernorDecision:
    messages: list[dict[str, Any]]
    estimated_prompt_tokens: int
    max_output_tokens: int


class UsageGovernor:
    """Fail closed when the estimated context exceeds its budget.

    Complete tool-call exchanges and policy instructions must reach the provider
    intact. The estimate includes message metadata and tool arguments; it is not
    a provider tokenizer or a billing limit.
    """

    def __init__(self, context_token_budget: int = 12_000, output_token_budget: int = 2_048):
        if context_token_budget < 256 or output_token_budget < 1:
            raise ValueError("usage budgets are too small")
        self.context_token_budget = context_token_budget
        self.output_token_budget = output_token_budget

    def prepare(self, messages: list[dict[str, Any]]) -> GovernorDecision:
        if not isinstance(messages, list) or not all(isinstance(item, dict) for item in messages):
            raise ValueError("messages must be a list of objects")
        encoded = json.dumps(messages, ensure_ascii=False, separators=(",", ":"))
        used = estimate_tokens(encoded)
        if used > self.context_token_budget:
            raise ValueError("context exceeds the configured budget; start a new task or increase the budget")
        return GovernorDecision([dict(item) for item in messages], used, self.output_token_budget)
