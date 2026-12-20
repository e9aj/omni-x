"""Deterministic per-task context and output limits."""
from __future__ import annotations

import hashlib
import json
import re
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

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
        # Task-local, bounded accounting cache. It stores only strings already
        # present in this task's messages and their JSON lengths. No data is
        # shared between governor instances or written to disk.
        self._content_lengths: OrderedDict[str, int] = OrderedDict()
        self._cached_characters = 0

    def _content_length(self, content: str) -> int:
        cached = self._content_lengths.get(content)
        if cached is not None:
            self._content_lengths.move_to_end(content)
            return cached
        length = len(json.dumps(content, ensure_ascii=False))
        if 4096 <= len(content) <= 2_000_000:
            while self._content_lengths and (len(self._content_lengths) >= 128 or
                    self._cached_characters + len(content) > 2_000_000):
                removed, _ = self._content_lengths.popitem(last=False)
                self._cached_characters -= len(removed)
            self._content_lengths[content] = length
            self._cached_characters += len(content)
        return length

    def _request_characters(self, messages: list[dict[str, Any]], additional_context: Any) -> int:
        # Small requests are cheaper to encode as a single object. For large
        # messages, reuse the exact encoded string lengths on later steps.
        if not any(isinstance(item.get("content"), str) and len(item["content"]) >= 4096 for item in messages):
            return len(json.dumps({"messages": messages, "additional_context": additional_context},
                                  ensure_ascii=False, separators=(",", ":")))
        def encoded(value: Any) -> int:
            return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))

        total = len('{"messages":[') + len('],"additional_context":') + 1 + encoded(additional_context)
        total += max(0, len(messages) - 1)
        for item in messages:
            content = item.get("content")
            if isinstance(content, str) and len(content) >= 4096:
                # Preserve every other field and its JSON escaping exactly.
                total += encoded({**item, "content": ""}) - 2 + self._content_length(content)
            else:
                total += encoded(item)
        return total

    def prepare(self, messages: list[dict[str, Any]], additional_context: Any = None, *,
                pseudo_tool_results: dict[int, str] | None = None) -> GovernorDecision:
        if not isinstance(messages, list) or not all(isinstance(item, dict) for item in messages):
            raise ValueError("messages must be a list of objects")
        original_chars = self._request_characters(messages, additional_context)
        original = (original_chars + 3) // 4
        replaced_chars = 0
        # Keep exact, large, repeated results once per tool name in this one
        # request. The tool message and call id remain intact; later copies
        # point back to the first result. No response cache or cross-task state
        # is retained. Small results are left untouched because a pointer costs
        # more than they save.
        # Dictionary equality checks the complete text. Compute the public
        # SHA-256 marker only for a duplicate, and reuse it within this call.
        seen: dict[tuple[str, str], tuple[str, str | None, int]] = {}
        call_names: dict[str, tuple[str | None, int] | None] = {}
        for call_index, message in enumerate(messages):
            calls = message.get("tool_calls") if message.get("role") == "assistant" else None
            if not isinstance(calls, list):
                continue
            for call in calls:
                if not isinstance(call, dict):
                    continue
                ident, function = call.get("id"), call.get("function")
                name = function.get("name") if isinstance(function, dict) else None
                if isinstance(ident, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", ident):
                    valid_name = name if isinstance(name, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", name) else None
                    call_names[ident] = None if ident in call_names else (valid_name, call_index)
        pseudo_seen: dict[tuple[str, str], tuple[int, str | None, int]] = {}
        prepared: list[dict[str, Any]] = []
        duplicates = 0
        for index, source in enumerate(messages):
            item = dict(source)
            # The execution loop supplies positions of actual pseudo-tool
            # results. Never infer these from arbitrary user text or prefixes.
            pseudo_name = (pseudo_tool_results or {}).get(index)
            content = item.get("content")
            if (item.get("role") == "user" and isinstance(pseudo_name, str)
                    and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", pseudo_name)
                    and isinstance(content, str) and len(content) >= 256
                    and content.startswith(f"OMNI-X tool result ({pseudo_name}):\n")):
                key = (pseudo_name, content)
                prior = pseudo_seen.get(key)
                if prior is None:
                    pseudo_seen[key] = (index, None, 0)
                else:
                    prior_index, marker, delta = prior
                    if marker is None:
                        digest = hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()
                        marker = (f"OMNI-X tool result ({pseudo_name}):\n"
                                  f"[Exact duplicate of tool result in message {prior_index + 1}; "
                                  f"original remains in this conversation. SHA-256 {digest}.]")
                        delta = self._content_length(content) - len(json.dumps(marker, ensure_ascii=False))
                        pseudo_seen[key] = (prior_index, marker, delta)
                    if delta > 0:
                        item["content"] = marker
                        replaced_chars += delta
                        duplicates += 1
            if item.get("role") == "tool":
                content = item.get("content")
                call_id = item.get("tool_call_id")
                # OpenAI-style tool messages commonly omit name. Resolve it only
                # from an unambiguous assistant call in this request.
                name = item.get("name")
                binding = call_names.get(call_id) if isinstance(call_id, str) else None
                bound_name = binding[0] if binding and binding[1] < index else None
                if name is None:
                    name = bound_name
                elif bound_name is not None and name != bound_name:
                    name = None
                # A marker must refer to a complete, safe identifier. Missing,
                # truncated or free-form IDs cannot identify an earlier result.
                if (isinstance(name, str) and isinstance(content, str) and len(content) >= 256 and isinstance(call_id, str)
                        and re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", call_id)):
                    key = (name, content)
                    prior = seen.get(key)
                    if prior is not None:
                        call_id, digest, encoded_delta = prior
                        if digest is None:
                            digest = hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()
                        item["content"] = (
                            f"[Exact duplicate of tool result {call_id}; original result remains in this conversation. "
                            f"SHA-256 {digest}; {len(content)} characters.]"
                        )
                        # Only the JSON string value changes. Count its encoded
                        # length exactly, including escapes, without serialising
                        # the entire conversation and schemas a second time.
                        if prior[1] is None:
                            encoded_delta = (self._content_length(content)
                                             - len(json.dumps(item["content"], ensure_ascii=False)))
                            seen[key] = (call_id, digest, encoded_delta)
                        if encoded_delta > 0:
                            replaced_chars += encoded_delta
                            duplicates += 1
                        else:
                            item["content"] = content
                    else:
                        seen[key] = (call_id, None, 0)
            prepared.append(item)
        used = (original_chars - replaced_chars + 3) // 4
        if used > self.context_token_budget:
            raise ValueError("context exceeds the configured budget; start a new task or increase the budget")
        return GovernorDecision(prepared, used, self.output_token_budget, original, max(0, original - used), duplicates)
