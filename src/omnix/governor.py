"""Deterministic per-task context and output limits."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from .optimize import estimate_tokens


@dataclass(frozen=True)
class GovernorDecision:
    messages: list[dict[str, Any]]
    estimated_prompt_tokens: int
    max_output_tokens: int
    original_prompt_tokens: int
    estimated_tokens_saved: int
    duplicate_tool_results: int

    @property
    def forecast_total_tokens(self) -> int:
        """Prompt estimate plus the configured output ceiling (not billing)."""
        return self.estimated_prompt_tokens + self.max_output_tokens


class UsageGovernor:
    """Bound request context and compress repeated tool data conservatively.

    Tool-call structure and policy instructions remain intact; only exact
    repeated large tool results are replaced with a pointer to the first
    identical result, and only inside this call. The estimate
    includes message metadata, tool arguments and schemas; it is not a provider
    tokenizer or a billing limit.
    """

    def __init__(self, context_token_budget: int = 12_000, output_token_budget: int = 2_048):
        if context_token_budget < 256 or output_token_budget < 1:
            raise ValueError("usage budgets are too small")
        self.context_token_budget = context_token_budget
        self.output_token_budget = output_token_budget

    def prepare(self, messages: list[dict[str, Any]], additional_context: Any = None) -> GovernorDecision:
        if not isinstance(messages, list) or not all(isinstance(item, dict) for item in messages):
            raise ValueError("messages must be a list of objects")
        original = estimate_tokens(json.dumps({"messages": messages, "additional_context": additional_context}, ensure_ascii=False, separators=(",", ":")))
        # Keep exact, large, repeated results once per tool name in this one
        # request. The tool message and call id remain intact; later copies
        # point back to the first result. No response cache or cross-task state
        # is retained. Small results are left untouched because a pointer costs
        # more than they save.
        # Dictionary equality checks the complete text. Compute the public
        # SHA-256 marker only for a duplicate, and reuse it within this call.
        seen: dict[tuple[str, str], tuple[str, str | None]] = {}
        prepared: list[dict[str, Any]] = []
        duplicates = 0
        for source in messages:
            item = dict(source)
            if item.get("role") == "tool" and isinstance(item.get("name"), str):
                content = item.get("content")
                if isinstance(content, str) and len(content) >= 256:
                    key = (item["name"], content)
                    prior = seen.get(key)
                    if prior is not None:
                        call_id, digest = prior
                        if digest is None:
                            digest = hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()
                            seen[key] = (call_id, digest)
                        item["content"] = (
                            f"[Exact duplicate of tool result {call_id}; original result remains in this conversation. "
                            f"SHA-256 {digest}; {len(content)} characters.]"
                        )
                        duplicates += 1
                    else:
                        seen[key] = (str(item.get("tool_call_id", "unknown"))[:128], None)
            prepared.append(item)
        # With no replacements the serialised request is unchanged. Avoid a
        # second full JSON encoding on the common path, including tool schemas.
        used = (estimate_tokens(json.dumps({"messages": prepared, "additional_context": additional_context}, ensure_ascii=False, separators=(",", ":")))
                if duplicates else original)
        if used > self.context_token_budget:
            raise ValueError("context exceeds the configured budget; start a new task or increase the budget")
        return GovernorDecision(prepared, used, self.output_token_budget, original, max(0, original - used), duplicates)
