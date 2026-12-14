"""Reproducible, offline benchmark for exact duplicate tool-result compression.

This reports OMNI-X's character-based token estimate, not provider billing.
No model, network endpoint, repository content or credentials are used.
"""
from __future__ import annotations

import hashlib
import json
import statistics
import time

from omnix.governor import UsageGovernor


def fixture() -> list[dict[str, str]]:
    result = ("synthetic line: deterministic fixture output\n" * 160).rstrip()
    messages = [{"role": "system", "content": "Preserve policy and cite the first exact tool result."},
                {"role": "user", "content": "Summarise the repeated local fixture."}]
    for index in range(8):
        messages.append({"role": "tool", "name": "read_file", "tool_call_id": f"fixture-{index}", "content": result})
    messages.append({"role": "tool", "name": "read_file", "tool_call_id": "distinct", "content": result + "\nunique tail"})
    return messages


def main() -> None:
    messages = fixture()
    governor = UsageGovernor(context_token_budget=100_000)
    samples = []
    decision = None
    for _ in range(100):
        started = time.perf_counter_ns()
        decision = governor.prepare(messages)
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
    assert decision is not None
    assert decision.messages[2]["content"] == messages[2]["content"]
    assert decision.messages[-1]["content"] == messages[-1]["content"]
    assert decision.duplicate_tool_results == 7
    assert all(decision.messages[index]["tool_call_id"] == messages[index]["tool_call_id"] for index in range(2, len(messages)))
    print(json.dumps({
        "fixture_sha256": hashlib.sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest(),
        "runs": len(samples),
        "original_estimated_prompt_tokens": decision.original_prompt_tokens,
        "compressed_estimated_prompt_tokens": decision.estimated_prompt_tokens,
        "estimated_tokens_saved": decision.estimated_tokens_saved,
        "estimated_reduction_percent": round(100 * decision.estimated_tokens_saved / decision.original_prompt_tokens, 2),
        "exact_duplicate_results": decision.duplicate_tool_results,
        "median_prepare_ms": round(statistics.median(samples), 3),
        "provider_reported_tokens": None,
        "claim": "synthetic offline fixture; character-based estimate, not actual model usage",
    }, sort_keys=True))


if __name__ == "__main__":
    main()
